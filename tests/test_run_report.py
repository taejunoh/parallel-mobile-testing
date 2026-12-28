import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import compare
import qa
from evidence import summarize


class RunReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.plan = dict(persona="Guest", goal="Show Finch42", steps=[
            {"input": {"target": {"id": "field"}, "text": "Finch42"}},
            {"expect": {"label": "Result Finch42"}}])
        self.job = dict(platform="android", usb=True, device="SERIAL123", app="org.example",
                        plan=self.plan, build="42", os_version="15", no_screenshots=True)
        self.driver = Mock()
        self.driver.visible_nodes.return_value = [{"id": "field", "label": "Result Finch42"}]
        connection = patch("qa.connect", return_value=self.driver)
        self.connect = connection.start()
        self.addCleanup(connection.stop)

    def run_case(self, **overrides):
        return qa.run_job(dict(self.job, **overrides), self.root, self.root)

    def test_cleanup_does_not_erase_failure(self):
        self.driver.close.side_effect = RuntimeError("lost ownership")
        with patch("qa.replay", return_value="FAIL"):
            report = self.run_case()
        self.assertEqual(report["test_status"], "FAIL")
        self.assertEqual(report["cleanup_status"], "BLOCKED")
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(report["cleanup_errors"], ["lost ownership"])
        self.assertIn("actions_finished", report)
        self.driver.close.assert_called_once()

    def test_action_and_cleanup_exceptions_are_independent(self):
        self.driver.enter_text.side_effect = RuntimeError("entry failed Finch42")
        self.driver.close.side_effect = RuntimeError("close failed SERIAL123")
        report = self.run_case()
        self.assertEqual(report["error"], "entry failed [redacted]")
        self.assertEqual(report["cleanup_errors"], ["close failed [redacted]"])
        self.assertIn("actions_finished", report)
        self.assertEqual(report["test_status"], "BLOCKED")

    def test_pass_and_cleanup_failure_do_not_look_clean(self):
        self.driver.close.side_effect = RuntimeError("close failed")
        report = self.run_case()
        self.assertEqual(report["test_status"], "PASS")
        self.assertEqual(report["status"], "BLOCKED")
        self.assertEqual(summarize(report)["status"], "BLOCKED")

    def test_redaction_and_real_report_comparison(self):
        report = self.run_case()
        self.assertEqual(summarize(report)["environment"], "physical")
        self.assertEqual(report["status"], "PASS")
        self.driver.enter_text.assert_called_once_with("id", "field", "Finch42")
        for f in self.root.glob("*.json"):
            self.assertNotIn("SERIAL123", f.read_text())
            self.assertNotIn("Finch42", f.read_text())
        with self.assertRaises(ValueError):
            qa.validate(json.loads((self.root / "plan.json").read_text()))
        before = compare.read(self.root / "report.json")
        with patch("qa.replay", return_value="FAIL"):
            later = self.run_case(build="43", include_plan_text=True)
        self.assertEqual(self.plan, json.loads((self.root / "plan.json").read_text()))
        self.assertNotIn("Finch42", json.dumps(later))
        self.assertNotEqual(report["run_id"], later["run_id"])
        result = compare.compare(before, compare.read(self.root / "report.json"))
        self.assertEqual(result["counts"], {"REGRESSION": 1})

    def test_cli_input_disables_images_by_default(self):
        self.addCleanup(os.umask, os.umask(0o077))
        path = self.root / "input.json"
        path.write_text(json.dumps(self.plan))
        args = ["qa.py", "android", "--app", "org.example", "--device", "emulator-5554",
                "--plan", str(path), "--build", "42", "--os-version", "15"]
        with patch.dict(os.environ, HOME=str(self.root)), patch.object(sys, "argv", args), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa.main(), 0)
        self.driver.snapshot.assert_not_called()
        report, = self.root.rglob("report.json")
        self.assertEqual(json.loads(report.read_text())["build"], "42")

    def test_virtual_management_is_explicit_and_never_for_hardware(self):
        raw = dict(platform="android", device="emulator-5554", app="org.example")
        for extra in ({}, {"usb": True, "device": "SERIAL123", "avd": "Guest"},
                      {"avd": "../Guest"}, {"avd": "Guest", "device": "emulator-5555"}):
            with self.assertRaises(ValueError):
                qa.read_job(dict(raw, **extra), self.root, False, True, manage_virtual=True)
        job = qa.read_job(dict(raw, avd="Guest"), self.root, False, manage_virtual=True)
        with patch("lifecycle.managed", side_effect=RuntimeError("busy")):
            report = qa.run_job(job, self.root, self.root)
        self.assertEqual(report["status"], "BLOCKED")
        self.connect.assert_not_called()

    def test_serialized_matrix_and_summary_privacy(self):
        (self.root / "input.json").write_text(json.dumps(self.plan))
        matrix = self.root / "matrix.json"
        row = dict(self.job, plan="input.json")
        del row["no_screenshots"]
        matrix.write_text(json.dumps([row, row]))
        args = ["qa.py", "parallel", "--matrix", str(matrix), "--usb", "--serialize-conflicts"]
        self.addCleanup(os.umask, os.umask(0o077))
        with patch.dict(os.environ, HOME=str(self.root)), patch.object(sys, "argv", args), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(qa.main(), 0)
        files = list(self.root.rglob("report.json"))
        self.assertEqual(len(files), 3)
        for f in files:
            self.assertNotIn("SERIAL123", f.read_text())
            self.assertNotIn("Finch42", f.read_text())
        rows = compare.read(min(files, key=lambda f: len(f.parts)))
        self.assertLessEqual(rows[0]["finished"], rows[1]["utc"])

    def test_serialized_jobs_do_not_reuse_unclean_target(self):
        self.driver.close.side_effect = RuntimeError("busy")
        result = qa.parallel([self.job, self.job], 1, self.root, self.root)
        self.assertEqual(self.connect.call_count, 1)
        self.assertEqual(result["runs"][1]["test_status"], "BLOCKED")
        self.assertIn("previous job", result["runs"][1]["error"])

    def test_android_dump_and_cleanup_failure(self):
        from android import Android
        with patch.object(Android, "_adb", side_effect=[b"device", b"1",
                RuntimeError("dump failed"), RuntimeError("removal failed")]), patch.object(Android, "_foreground"):
            self.connect.return_value = Android("emulator-5554", "org.example")
            with patch.object(Android, "launch"):
                report = self.run_case()
        self.assertEqual(report["error"], "dump failed")
        self.assertEqual(report["cleanup_errors"], ["removal failed"])
