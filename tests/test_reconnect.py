import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

import qa
from evidence import summarize


class ReconnectionTests(unittest.TestCase):
    phone = "12345678-1234567890abcdef"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, {"HOME": str(self.root)}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.umask, os.umask(0o077))

    def invoke(self, *args):
        with patch.object(sys, "argv", ["qa.py", *args]), contextlib.redirect_stdout(io.StringIO()):
            return qa.main()

    def read(self):
        report, = self.root.rglob("report.json")
        return json.loads(report.read_text())

    def test_connection_only(self):
        for platform, flag, serial, target in [
            ("android", "--wireless", "PIXEL123", "android.Android"),
            ("ios", "--shared-wda", self.phone, "ios.IOS")
        ]:
            with self.subTest(platform=platform), patch(target) as driver:
                os.environ["PMT_SHARED_CHILD"] = "1"
                self.assertEqual(self.invoke(platform, flag, "--device", serial, "--check-connection"), 0)
                driver.return_value.launch.assert_not_called()
                if platform == "ios":
                    driver.return_value.check_connection.assert_called_once_with()
                    self.assertTrue(driver.call_args.kwargs["shared"])
                else:
                    self.assertTrue(driver.call_args.kwargs["wireless"])
                report = self.read()
                self.assertNotIn(serial, json.dumps(report))
                self.assertEqual(report["status"], "READY")
                evidence = summarize(report)
                self.assertEqual(evidence["environment"], "physical")
                self.assertEqual(evidence["status"], "INSPECTED")
                self.assertEqual(summarize(dict(report, check_connection=False, status="PASS",
                                               events=[{"result": "MATCHED"}]))["environment"], "physical")
                next(self.root.rglob("report.json")).unlink()

    def test_single_wrapper_and_busy(self):
        with patch("ios.shared_runner", return_value=Path("/example/wda-shared")), \
                patch("qa.subprocess.run", return_value=Mock(returncode=1, stderr=b"Another project is using WDA")) as run:
            os.environ["WDA_URL"] = "stale"
            self.assertEqual(self.invoke("ios", "--shared-wda", "--device", self.phone,
                                         "--check-connection"), 2)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][:2], ["/example/wda-shared", "run"])
            self.assertNotIn("WDA_URL", run.call_args.kwargs["env"])
            self.assertEqual(run.call_args.kwargs["env"]["PMT_SHARED_CHILD"], "1")

    def test_disallow_mixed_modes(self):
        for args in [
            ["android", "--wireless", "--usb", "--device", "PIXEL123"],
            ["android", "--wireless", "--device", "emulator-5554"],
            ["ios", "--shared-wda", "--device", self.phone, "--app", "org.example"],
            ["ios", "--device", self.phone],
        ]:
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
                self.invoke(*args, "--check-connection")
            self.assertEqual(exc.exception.code, 2)
        self.assertFalse(list(self.root.iterdir()))

    def test_no_replay_after_connection_failure(self):
        with patch("android.Android", side_effect=RuntimeError("unavailable")), patch("qa.replay") as replay:
            self.assertEqual(self.invoke("android", "--wireless", "--device", "PIXEL123",
                                         "--app", "org.example"), 2)
            replay.assert_not_called()
            self.assertEqual(summarize(self.read())["status"], "BLOCKED")
