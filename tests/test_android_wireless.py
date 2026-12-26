import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from android import Android


class WirelessTests(unittest.TestCase):
    address = "192.168.1.10:32123"
    name = "adb-PIXEL123-abc123._adb-tls-connect._tcp"
    listing = b"adb-PIXEL123-abc123 _adb-tls-connect._tcp. 192.168.1.10:32123\n"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        for mock in (patch.dict(os.environ, {"HOME": str(self.home)}, clear=True),
                     patch("android.time.sleep"), patch.object(Android, "_adb", autospec=True,
                                                               side_effect=self.reply)):
            mock.start()
            self.addCleanup(mock.stop)
        self.commands = []
        self.rows = b""
        self.mdns = self.listing
        self.after = self.row(self.address)
        self.transport = self.address
        self.hardware = b"PIXEL123"

    def row(self, serial):
        return (serial + " device product:example transport_id:42\n").encode()

    def reply(self, driver, *args):
        self.commands.append((driver._target.copy(), args))
        if args == ("devices", "-l"):
            return self.rows
        if args == ("mdns", "services"):
            return self.mdns
        if args[0] == "connect":
            self.rows = self.after
            return b"connected"
        self.assertEqual(driver._target, ["-t", "42"])
        return {("get-serialno",): self.transport.encode(), ("get-state",): b"device",
                ("shell", "getprop", "ro.serialno"): self.hardware,
                ("shell", "getprop", "ro.kernel.qemu"): b"",
                ("shell", "getprop", "ro.boot.qemu"): b"0"}[args]

    def run_driver(self):
        return Android("PIXEL123", "com.example", wireless=True)

    def test_existing_service_bound_without_discovery(self):
        self.transport = self.name
        self.rows = self.row(self.name)
        self.assertEqual(self.run_driver()._target, ["-t", "42"])
        self.assertEqual([args for target, args in self.commands if not target], [("devices", "-l")])

    def test_existing_verified_local_tunnel_is_reused_but_never_dialed(self):
        self.transport = "127.0.0.1:45678"
        self.rows = self.row(self.transport)
        os.environ["PMT_ANDROID_LAST_ADDRESS"] = self.transport
        self.run_driver()
        del os.environ["PMT_ANDROID_LAST_ADDRESS"]
        self.run_driver()
        self.rows = self.mdns = b""
        self.assertRaisesRegex(RuntimeError, "No wireless endpoint", self.run_driver)
        self.assertFalse(any(args[0] == "connect" for _, args in self.commands))

    def test_existing_numeric_endpoint(self):
        self.rows = self.row(self.address)
        self.run_driver()
        self.assertFalse(any(args[0] == "connect" for _, args in self.commands))

    def test_connect_rediscover_and_use_private_cache(self):
        self.mdns += self.listing.replace(b"PIXEL123", b"PIXEL1234").replace(b"32123", b"33333")
        self.mdns += self.listing.replace(b"connect", b"pairing").replace(b"32123", b"34444")
        driver = self.run_driver()
        path = driver._address_file()
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.read_text(), self.address)
        self.mdns = self.rows = b""
        self.run_driver()
        self.assertEqual([a for _, a in self.commands if a[0] == "connect"],
                         [("connect", self.address)] * 2)
        self.assertRaises(RuntimeError, Android, "OTHER", "com.example", wireless=True)

    def test_fallback_only_on_discovery_miss(self):
        self.mdns = b""
        os.environ["PMT_ANDROID_LAST_ADDRESS"] = self.address
        self.run_driver()
        self.assertIn(([], ("connect", self.address)), self.commands)

    def test_numeric_cache_reused_without_discovery(self):
        self.run_driver()
        self.commands.clear()
        self.run_driver()
        self.assertEqual([args for target, args in self.commands if not target], [("devices", "-l")])

    @patch("android.time.sleep")
    def test_offline_alias_and_delayed_authorization(self, sleep):
        self.rows = self.row(self.name).replace(b"device", b"offline")
        self.after = self.rows + self.row(self.address).replace(b"device", b"offline")
        def ready(_):
            self.rows = self.row(self.name).replace(b"device", b"offline") + self.row(self.address)
        sleep.side_effect = ready
        self.run_driver()
        sleep.assert_called_once()
        self.assertEqual(sum(args[0] == "connect" for _, args in self.commands), 1)

    def test_persistent_offline_is_never_used(self):
        self.rows = self.after = self.row(self.address).replace(b"device", b"offline")
        self.assertRaises(RuntimeError, self.run_driver)
        self.assertFalse(any(target for target, _ in self.commands))
        self.assertEqual(sum(args[0] == "connect" for _, args in self.commands), 1)

    def test_no_cross_device_or_unverified_access(self):
        for self.rows in (self.row(self.name) * 2,
                          self.row(self.name).replace(b"device", b"unauthorized"),
                          self.row(self.name).replace(b"42", b"-2")):
            self.commands.clear()
            self.assertRaises(RuntimeError, self.run_driver)
            self.assertEqual(self.commands, [([], ("devices", "-l"))])

    def test_never_connect_to_ambiguous_or_invalid_endpoint(self):
        for self.mdns in (self.listing + self.listing.replace(b"32123", b"33333"),
                          self.listing.replace(b"192.168.1.10", b"127.0.0.1"),
                          self.listing.replace(b"192.168.1.10", b"8.8.8.8"),
                          self.listing.replace(b"32123", b"99999"),
                          self.listing.replace(b"PIXEL123", b"PIXEL1234")):
            self.assertRaises(RuntimeError, self.run_driver)
        self.assertFalse(any(args[0] == "connect" for _, args in self.commands))

    def test_identity_mismatch_does_not_persist(self):
        self.hardware = b"OTHER"
        with self.assertRaisesRegex(RuntimeError, "identity mismatch"):
            self.run_driver()
        self.assertFalse(list(self.home.iterdir()))

    def test_connect_success_is_not_proof(self):
        self.after = b""
        self.assertRaises(RuntimeError, self.run_driver)
        self.assertEqual(sum(args[0] == "devices" for _, args in self.commands), 4)

    def test_invalid_mode_or_target(self):
        for value in ("adb-OTHER", "emulator-5554", self.address):
            self.assertRaises(RuntimeError, Android, value, "com.example", wireless=True)
        self.assertRaises(RuntimeError, Android, "PIXEL123", "com.example", physical=True, wireless=True)
        self.assertFalse(self.commands)
