import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import apple
from apple import execute, matched, validate, verdict, preflight
from apple_health import Preflight
from qa import read_job

PHONE = "00000000-0000-0000-0000-000000000001"
WATCH = "00000000-0000-0000-0000-000000000002"
DEVICES = {"phone": PHONE, "watch": WATCH}
FLOW = [
    ["phone", "App", "UITests/Flow/testSend"],
    ["watch", "Watch", "UITests/Flow/testReply"],
]


def summary(uid):
    return dict(
        result="Passed",
        passedTests=1,
        failedTests=0,
        skippedTests=0,
        devicesAndConfigurations=[{"device": {"deviceId": uid}}],
    )


class AppleTests(unittest.TestCase):
    def test_destinations_and_single_watch(self):
        validate(FLOW, DEVICES, False)
        validate(FLOW[1:], {"watch": WATCH}, False)
        validate(FLOW[1:], {"watch": "00008030-0000000000000001"}, True)
        for devices, physical in [
            (DEVICES, True),
            ({"phone": PHONE, "watch": PHONE}, False),
            ({"watch": WATCH}, False),
            ({"watch": "auto"}, False),
        ]:
            with self.assertRaises(ValueError):
                validate(FLOW, devices, physical)

    def test_reject_ambiguous_scope(self):
        for row in [
            [],
            ["watch", "-alltargets", "UITests/Flow/testA"],
            ["watch", "App", "UITests"],
            ["watch", "App", "UITests/A/testA;echo"],
        ]:
            with self.assertRaises(ValueError):
                validate([row], {"watch": WATCH}, False)

    def test_fail_closed(self):
        self.assertEqual(verdict(summary(WATCH), WATCH, 0), "PASS")
        self.assertEqual(verdict(summary(WATCH), PHONE, 0), "BLOCKED")
        self.assertEqual(verdict(summary(WATCH), WATCH, 65), "BLOCKED")
        for key, value in [
            ("passedTests", 0),
            ("passedTests", 2),
            ("skippedTests", 1),
            ("expectedFailures", 1),
            ("result", "Unknown"),
        ]:
            self.assertEqual(
                verdict(dict(summary(WATCH), **{key: value}), WATCH, 0), "BLOCKED"
            )
        self.assertEqual(
            verdict(dict(summary(WATCH), failedTests=1), WATCH, 65), "FAIL"
        )

    @patch("apple.output")
    def test_reject_unpaired(self, output):
        sims = [
            dict(
                udid=uid,
                state="Booted",
                isAvailable=True,
                deviceTypeIdentifier="sim." + kind,
            )
            for uid, kind in [(WATCH, "Apple-Watch-42"), (PHONE, "iPhone-17")]
        ]
        output.side_effect = [{"devices": {"runtime": sims}}, {"pairs": {}}]
        with self.assertRaisesRegex(ValueError, "pair"):
            preflight(DEVICES, False, None)

    def test_locked_hardware(self):
        uid = "00008030-0000000000000001"

        def info(cmd, **kwargs):
            data = dict(
                hardwareProperties=dict(
                    udid=uid, reality="physical", deviceType="appleWatch"
                ),
                deviceProperties=dict(
                    developerModeStatus="enabled", ddiServicesAvailable=True
                ),
                connectionProperties=dict(pairingState="paired"),
            )
            if "lockState" in cmd:
                data = {"passcodeRequired": True}
            Path(cmd[-1]).write_text(json.dumps({"result": data}))

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("apple.sp.run", side_effect=info),
        ):
            with self.assertRaisesRegex(ValueError, "Unlock"):
                preflight({"watch": uid}, True, Path(tmp))

    def test_case_identity(self):
        case = {
            "nodeType": "Test Case",
            "result": "Passed",
            "nodeIdentifierURL": "test://demo/" + FLOW[0][2],
        }
        tree = {"testNodes": [{"children": [case]}]}
        self.assertTrue(matched(tree, FLOW[0][2]))
        self.assertFalse(matched(tree, FLOW[1][2]))
        self.assertFalse(matched({"testNodes": [case, case]}, FLOW[0][2]))

    @patch("apple.preflight")
    @patch("apple.output")
    @patch("apple.sp.run")
    def test_sequence_stops_on_failure(self, run, output, ready):
        def fake(cmd, **kwargs):
            Path(cmd[cmd.index("-resultBundlePath") + 1]).mkdir()
            return unittest.mock.Mock(returncode=0)

        run.side_effect = fake
        output.side_effect = [
            summary(PHONE),
            {
                "testNodes": [
                    {
                        "nodeType": "Test Case",
                        "result": "Passed",
                        "nodeIdentifierURL": "test://demo/" + FLOW[0][2],
                    }
                ]
            },
            dict(summary(WATCH), failedTests=1),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "reports"
            folder.mkdir()
            report = dict(phases=[], run="abc")
            self.assertEqual(
                execute(
                    Path("Demo.xcodeproj"), DEVICES, False, FLOW + FLOW, folder, report
                ),
                "FAIL",
            )
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertIn("PMT_RUN_ID=abc", call.args[0])
                self.assertNotIn("-allowProvisioningUpdates", call.args[0])

    def physical_main(self, ready, storage=()):
        phone, watch = "00008030-0000000000000001", "00008030-0000000000000002"

        def fake(cmd, **kwargs):
            Path(cmd[cmd.index("-resultBundlePath") + 1]).mkdir()
            return unittest.mock.Mock(returncode=0)

        case = {"nodeType": "Test Case", "result": "Passed",
                "nodeIdentifierURL": "test://demo/" + FLOW[0][2]}
        with tempfile.TemporaryDirectory() as tmp:
            project, flow = Path(tmp) / "Demo.xcodeproj", Path(tmp) / "flow.json"
            project.mkdir()
            flow.write_text(json.dumps(FLOW))
            with (
                patch("apple.Path.home", return_value=Path(tmp)),
                patch("apple.sp.run", side_effect=fake) as run,
                patch("apple.output", side_effect=[summary(phone), {"testNodes": [case]}]),
                patch("apple.preflight", side_effect=ready),
                patch("apple.phone_storage", side_effect=list(storage)) as probe,
                patch("apple.os.umask"),
                patch("builtins.print"),
                patch("sys.argv", ["apple.py", "--physical", "--phone", phone, "--watch", watch,
                                   "--project", str(project), "--flow", str(flow),
                                   "--min-free-mib", "512"]),
            ):
                self.assertEqual(apple.main(), 2)
                report = json.loads(next(Path(tmp).rglob("report.json")).read_text())
        return report, run, probe

    def test_storage_is_rechecked_before_later_phases(self):
        blocked = dict(status="BLOCKED", free_bytes=1, minimum_mib=512)

        def ready(devices, physical, scratch, health, minimum_mib):
            health["phone"] = dict(checks=dict(storage="PASS"), storage=dict(status="PASS"))

        report, run, probe = self.physical_main(ready, [blocked])
        self.assertEqual(run.call_count, 1)
        probe.assert_called_once_with("00008030-0000000000000001", 512)
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["error"], "phone check storage")
        self.assertEqual(len(report["phases"]), 1)
        self.assertEqual(report["health"]["phone"]["storage"], blocked)
        self.assertEqual(report["health"]["phone"]["checks"]["storage"], "BLOCKED")

    def test_preflight_reason_reaches_report(self):
        report, run, _ = self.physical_main(Preflight("Unlock the phone"))
        self.assertEqual(report["error"], "Unlock the phone")
        run.assert_not_called()

    def test_matrix_cannot_authorize_hardware(self):
        raw = dict(platform="android", device="USB123", app="org.example", usb=True)
        with self.assertRaises(ValueError):
            read_job(raw, Path.cwd(), False)
        self.assertTrue(read_job(raw, Path.cwd(), False, allow_usb=True)["usb"])
