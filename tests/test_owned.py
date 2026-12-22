import argparse
import io
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import owned
from apple_health import Preflight, physical_preflight

UID = "00000000-0000000000000001"
BUNDLE = "org.example.qa17.runner.xctrunner"
URL = "file:///private/var/containers/Bundle/Application/AAAAAAAA-1234-1234-1234-111111111111/QA.app"


def inventory(url=URL):
    return {"apps": [dict(bundleIdentifier=BUNDLE, bundleVersion="19",
                          builtByDeveloper=True, url=url)]}


class OwnedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        app = root / "Fixture.app"
        app.mkdir()
        (app / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier=BUNDLE, CFBundlePackageType="APPL", CFBundleVersion="19",
            CFBundleSupportedPlatforms=["WatchOS"])))
        self.args = argparse.Namespace(action="install", device=UID, target="watch",
                                       bundle_id=BUNDLE, build="19", receipt=root / "r.json", app=app,
                                       min_free_mib=None)
        self.patches = []
        for target in ("ROOT", "physical_preflight", "control", "sp.run"):
            item = patch("owned." + target, root) if target == "ROOT" else patch("owned." + target)
            self.patches.append(item.start())
            self.addCleanup(item.stop)
        _, self.preflight, self.control, self.run = self.patches
        self.run.return_value.stdout = plistlib.dumps({
            "get-task-allow": True, "application-identifier": "A123456789." + BUNDLE})
        self.install = {"installedApplications": [dict(bundleID=BUNDLE, installationURL=URL)]}

    def installed(self):
        self.control.side_effect = [{"apps": []}, self.install, inventory()]
        owned.manage(self.args)
        self.args.action = "remove"
        self.control.reset_mock(side_effect=True)

    def phone(self, platforms=("iPhoneOS",)):
        self.args.target, self.args.min_free_mib = "phone", 512
        (self.args.app / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier=BUNDLE, CFBundlePackageType="APPL", CFBundleVersion="19",
            CFBundleSupportedPlatforms=list(platforms))))

    def refused(self):
        with self.assertRaises(ValueError):
            owned.manage(self.args)
        self.control.assert_not_called()
        self.assertFalse(self.args.receipt.exists())

    def test_phone_storage_gate(self):
        self.phone()
        self.preflight.side_effect = physical_preflight
        details = dict(
            hardwareProperties=dict(udid=UID, reality="physical", deviceType="iPhone"),
            deviceProperties=dict(developerModeStatus="enabled", ddiServicesAvailable=True),
            connectionProperties=dict(pairingState="paired", tunnelState="connected"))
        for status in ("BLOCKED", "UNKNOWN"):
            with (patch("apple_health.query", side_effect=[
                    (details, None), ({"passcodeRequired": False}, None)]),
                  patch("apple_health.phone_storage",
                        return_value=dict(status=status)) as storage):
                self.refused()
            storage.assert_called_once_with(UID, 512)

    def test_storage_threshold_scope(self):
        self.args.min_free_mib = 512
        self.refused()
        self.phone()
        for value in (None, 0):
            self.args.min_free_mib = value
            self.refused()
        self.preflight.assert_not_called()

    def test_phone_install_passes_threshold(self):
        self.phone()
        self.control.side_effect = [{"apps": []}, self.install, inventory()]
        owned.manage(self.args)
        self.assertEqual(self.preflight.call_args.args[3], 512)
        self.args.action = "remove"
        del self.args.min_free_mib
        self.control.side_effect = [inventory(), {}, {"apps": []}]
        owned.manage(self.args)
        self.assertIsNone(self.preflight.call_args.args[3])

    def test_embedded_watch_app_is_refused(self):
        self.phone()
        for name in ("Watch", "com.apple.WatchPlaceholder"):
            (self.args.app / name).mkdir()
            self.refused()
            (self.args.app / name).rmdir()
        self.run.assert_not_called()

    def test_platform_must_match_target(self):
        for platforms in (["WatchOS"], ["iPhoneSimulator"], ["iPhoneOS", "WatchOS"], []):
            self.phone(platforms)
            self.refused()
        self.args.target, self.args.min_free_mib = "watch", None
        for platforms in (["iPhoneOS"], ["WatchSimulator"]):
            info = plistlib.loads((self.args.app / "Info.plist").read_bytes())
            info["CFBundleSupportedPlatforms"] = platforms
            (self.args.app / "Info.plist").write_bytes(plistlib.dumps(info))
            self.refused()
        del info["CFBundleSupportedPlatforms"]
        (self.args.app / "Info.plist").write_bytes(plistlib.dumps(info))
        self.refused()
        self.run.assert_not_called()

    def test_main_reports_only_sanitized_reasons(self):
        argv = ["owned.py", "remove", "--target", "watch", "--device", UID,
                "--bundle-id", BUNDLE, "--build", "19", "--receipt", "r.json"]
        generic = "BLOCKED. Inspect local receipt and device state before retrying.\n"
        for error, message in [
            (Preflight("Unlock the watch"), "BLOCKED. Unlock the watch\n"),
            (ValueError("private"), generic),
            (KeyboardInterrupt(), generic),
        ]:
            with (patch("owned.manage", side_effect=error), patch("sys.argv", argv),
                  patch("owned.os.umask"), patch("sys.stderr", new_callable=io.StringIO) as err):
                with self.assertRaises(SystemExit) as exit_:
                    owned.main()
            self.assertEqual((exit_.exception.code, err.getvalue()), (2, message))

    def test_install_and_remove(self):
        self.installed()
        text = self.args.receipt.read_text()
        self.assertNotIn(UID, text)
        self.assertNotIn(URL, text)
        self.assertEqual(self.args.receipt.stat().st_mode & 0o777, 0o600)
        self.control.side_effect = [inventory(), {}, {"apps": []}]
        owned.manage(self.args)
        self.assertEqual(self.control.call_args_list[1].args, (UID, "uninstall", "app", BUNDLE))
        self.assertEqual(json.loads(self.args.receipt.read_text())["state"], "removed")
        self.control.reset_mock()
        with self.assertRaises(ValueError):
            owned.manage(self.args)
        self.control.assert_not_called()

    def test_preexisting_or_unknown_inventory(self):
        for response in (inventory(), {}, {"apps": None}, {"apps": [{}, {}]}):
            self.control.reset_mock()
            self.control.return_value = response
            with self.assertRaises((ValueError, KeyError)):
                owned.manage(self.args)
            self.assertEqual(self.control.call_count, 1)
            self.assertFalse(self.args.receipt.exists())

    def test_reject_production_mismatch_unsigned_or_distribution(self):
        for key, wrong in (("bundle_id", "org.example.public"), ("build", "18"),
                           ("bundle_id", "org.example.qa999"), ("device", "phone")):
            with patch.object(self.args, key, wrong), self.assertRaises(ValueError):
                owned.manage(self.args)
        self.run.return_value.stdout = plistlib.dumps({"get-task-allow": False})
        with self.assertRaises(ValueError):
            owned.manage(self.args)
        self.run.side_effect = subprocess.CalledProcessError(1, "codesign")
        with self.assertRaises(subprocess.CalledProcessError):
            owned.manage(self.args)
        self.control.assert_not_called()

    def test_mismatched_or_missing_path_leaves_pending(self):
        self.control.side_effect = [{"apps": []}, self.install, inventory(URL.replace("AAAA", "BBBB"))]
        with self.assertRaises(ValueError):
            owned.manage(self.args)
        self.assertEqual(json.loads(self.args.receipt.read_text())["state"], "pending")
        self.args.action = "remove"
        with self.assertRaises(KeyError):
            owned.manage(self.args)
        self.assertEqual(self.control.call_count, 3)

    def test_replacement_is_not_removed(self):
        self.installed()
        for url in (URL.replace("AAAA", "BBBB"), "", "file:///tmp/QA.app"):
            self.control.reset_mock()
            self.control.return_value = inventory(url)
            with self.assertRaises(ValueError):
                owned.manage(self.args)
            self.assertEqual(self.control.call_count, 1)

    def test_wrong_device_build_role_or_bundle_is_not_removed(self):
        self.installed()
        for key, wrong in (("device", UID[:-1]+"2"), ("target", "phone"), ("build", "20"),
                           ("bundle_id", "org.example.qa2")):
            with patch.object(self.args, key, wrong), self.assertRaises(ValueError):
                owned.manage(self.args)
        self.control.assert_not_called()

    def test_unconfirmed_removal_is_not_success(self):
        self.installed()
        self.control.side_effect = [inventory(), {}, inventory()]
        with self.assertRaises(ValueError):
            owned.manage(self.args)
        self.assertEqual(json.loads(self.args.receipt.read_text())["state"], "installed")

    def test_reused_receipt_never_installs(self):
        self.args.receipt.write_text("old")
        self.control.return_value = {"apps": []}
        with self.assertRaises(FileExistsError):
            owned.manage(self.args)
        self.assertEqual(self.args.receipt.read_text(), "old")
        self.assertEqual(self.control.call_count, 1)
