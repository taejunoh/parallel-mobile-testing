import json
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

import apple
from apple_health import diagnose, failure, phone_storage, physical_preflight

PHONE = "00008030-0000000000000001"
WATCH = "00008030-0000000000000002"


def details(uid, tunnel="connected"):
    return dict(
        hardwareProperties=dict(
            udid=uid, reality="physical", deviceType="iPhone" if uid == PHONE else "appleWatch"
        ),
        deviceProperties=dict(developerModeStatus="enabled", ddiServicesAvailable=True),
        connectionProperties=dict(pairingState="paired", tunnelState=tunnel),
    )


class HealthTests(unittest.TestCase):
    def test_nested_domains_and_redaction(self):
        error = b"secret (com.apple.dt.CoreDeviceError error 4016) remoteServiceDiscoveryTrustedConnectivityAvailable"
        self.assertEqual(failure(error)["reason"], "required_device_state_unavailable")
        error += b" (com.apple.dt.RemotePairingError error 1007)"
        self.assertEqual(failure(error)["reason"], "bluetooth_invalidated_before_tunnel")
        error += b" (com.apple.dt.RemotePairingError error 1034 (0x40A))"
        self.assertEqual(failure(error), dict(
            reason="bluetooth_timeout", codes=[4016, 1007, 1034],
            trusted_connectivity_required=True,
        ))
        self.assertEqual(failure(b"other error 1007")["codes"], [])

    def test_nserror_form(self):
        for name, code, reason in [
            ("CoreDeviceError", 4016, "required_device_state_unavailable"),
            ("RemotePairingError", 1007, "bluetooth_invalidated_before_tunnel"),
            ("RemotePairingError", 1034, "bluetooth_timeout"),
        ]:
            error = f"Error Domain=com.apple.dt.{name} Code={code} \"private\"".encode()
            self.assertEqual(failure(error), dict(reason=reason, codes=[code]))
        self.assertEqual(failure(b"Domain=com.apple.dt.RemotePairingError Code=10340")["codes"], [])

    @patch("apple_health.query")
    def test_tunnel_is_read_again_after_lock_query(self, probe):
        unlocked = ({"passcodeRequired": False}, None)
        for second, expected in [
            ((details(WATCH), None), "READY"),
            ((details(WATCH, "disconnected"), None), "BLOCKED"),
            ((details(PHONE), None), "BLOCKED"),
            (({"connectionProperties": []}, None), "BLOCKED"),
            ((None, dict(reason="query_timeout")), "BLOCKED"),
        ]:
            probe.reset_mock()
            probe.side_effect = [(details(WATCH, "disconnected"), None), unlocked, second]
            result = diagnose("watch", WATCH, None)
            self.assertEqual(result["status"], expected, second)
            self.assertEqual(result["checks"]["tunnel"],
                             "PASS" if expected == "READY" else "BLOCKED")
            self.assertEqual(probe.call_count, 3)

    @patch("apple_health.phone_storage", return_value=dict(status="BLOCKED"))
    @patch("apple_health.query")
    def test_omitted_tunnel_is_not_reported_as_the_failure(self, probe, storage):
        data = details(PHONE)
        del data["connectionProperties"]["tunnelState"]
        probe.side_effect = [(data, None), ({"passcodeRequired": False}, None)]
        with self.assertRaises(ValueError) as error:
            physical_preflight({"phone": PHONE}, None, {}, 512)
        self.assertEqual(str(error.exception), "phone check storage")
        self.assertEqual(probe.call_count, 2)

    @patch("apple_health.sp.check_output")
    def test_immediate_bytes_threshold_and_invalid_data(self, probe):
        probe.return_value = b"1048576\n"
        self.assertEqual(phone_storage(PHONE, 1)["status"], "PASS")
        self.assertEqual(probe.call_args.args[0], [
            "ideviceinfo", "-u", PHONE, "-q", "com.apple.disk_usage",
            "-k", "AmountDataAvailable",
        ])
        for value in [b"0", b"1048575"]:
            probe.return_value = value
            self.assertEqual(phone_storage(PHONE, 1)["status"], "BLOCKED")
        for value in [b"-1", b"1 MiB", b""]:
            probe.return_value = value
            self.assertEqual(phone_storage(PHONE, 1)["status"], "UNKNOWN")
        for exc in [FileNotFoundError(), sp.TimeoutExpired("probe", 10)]:
            probe.side_effect = exc
            self.assertEqual(phone_storage(PHONE, 1)["status"], "UNKNOWN")

    @patch("apple_health.query")
    def test_identity_and_pairing_stop_before_lock(self, probe):
        for data in [details(PHONE), details(WATCH), {}]:
            if "connectionProperties" in data:
                data["connectionProperties"]["pairingState"] = "unpaired"
            probe.return_value = (data, None)
            result = diagnose("watch", WATCH, None)
            self.assertEqual(result["status"], "BLOCKED")
            self.assertEqual(result["checks"]["unlocked"], "UNKNOWN")
            probe.assert_called_once()
            probe.reset_mock()

    @patch("apple_health.query")
    def test_pairing_does_not_prove_tunnel(self, probe):
        data = details(WATCH, "disconnected")
        data["deviceProperties"]["ddiServicesAvailable"] = False
        probe.side_effect = [(data, None), (None, dict(reason="bluetooth_timeout"))]
        result = diagnose("watch", WATCH, None)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["checks"]["pairing"], "PASS")
        self.assertEqual(result["checks"]["tunnel"], "BLOCKED")
        self.assertEqual(result["checks"]["unlocked"], "UNKNOWN")
        self.assertEqual(result["errors"]["lockState"]["reason"], "bluetooth_timeout")

    @patch("apple_health.sp.check_output", side_effect=FileNotFoundError)
    @patch("apple_health.query")
    def test_required_storage_blocks_missing_probe(self, probe, storage):
        probe.side_effect = [(details(PHONE), None), ({"passcodeRequired": False}, None)] * 2
        self.assertEqual(diagnose("phone", PHONE, None)["status"], "READY")
        result = diagnose("phone", PHONE, None, 512)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["checks"]["storage"], "UNKNOWN")

    def test_doctor_read_only_and_checks_both_destinations(self):
        def fake(cmd, **kwargs):
            self.assertEqual(cmd[:4], ["xcrun", "devicectl", "device", "info"])
            uid = cmd[cmd.index("--device") + 1]
            if uid == PHONE:
                raise sp.CalledProcessError(1, cmd, stderr=b"private details")
            data = details(uid) if cmd[4] == "details" else {"passcodeRequired": False}
            Path(cmd[-1]).write_text(json.dumps({"result": data}))

        for args, expected in [([], "READY"), (["--phone", PHONE], "BLOCKED")]:
            with (
                tempfile.TemporaryDirectory() as tmp,
                patch("apple.Path.home", return_value=Path(tmp)),
                patch("apple.sp.run", side_effect=fake),
                patch("apple.os.umask"),
                patch("builtins.print"),
                patch("sys.argv", ["apple.py", "--physical", "--doctor", "--watch", WATCH] + args),
            ):
                self.assertEqual(apple.main(), 0 if expected == "READY" else 2)
                raw = next(Path(tmp).rglob("report.json")).read_text()
                report = json.loads(raw)
                self.assertEqual(report["status"], expected)
                self.assertEqual(report["health"]["watch"]["status"], "READY")
                self.assertEqual(report["phases"], [])
                for secret in [PHONE, WATCH, "private details"]:
                    self.assertNotIn(secret, raw)
                self.assertFalse(list(Path(tmp).rglob("*-details.json")))

    def test_doctor_rejects_ambiguous_scope(self):
        for args in [[], ["--physical", "--flow", "flow.json"],
                     ["--physical", "--watch", WATCH, "--min-free-mib", "1"],
                     ["--physical", "--phone", PHONE, "--min-free-mib", "0"]]:
            with patch("sys.argv", ["apple.py", "--doctor"] + args), patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    apple.main()
