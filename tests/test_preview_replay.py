import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

import compare
import evidence
from preview_replay import retain_video, validate_plan


SCRIPTS = Path(__file__).resolve().parents[1] / "skills/parallel-mobile-testing/scripts"


class PreviewPlanTests(unittest.TestCase):
    def test_bundled_plan_checks_one_saved_trail_and_no_empty_state(self):
        plan = SCRIPTS.parent / "references/preview-pine-ridge.json"
        steps = validate_plan(json.loads(plan.read_text()))
        self.assertEqual(len(steps), 10)
        self.assertEqual(steps[-2:], [
            {"count": {"text": "Pine Ridge", "equals": 1}},
            {"count": {"text": "No saved trails", "equals": 0}},
        ])

    def test_reviewed_actions_and_boundaries(self):
        validate_plan({"steps": [{"expect": "x" * 160}]})
        validate_plan({"steps": [{"tap": "View saved"}] * 99
                       + [{"count": {"text": "Pine Ridge", "equals": 1000}}]})
        validate_plan({"steps": [
            {"expect": "No saved trails"},
            {"tap": "Back"},
            {"tap": "Save trail"},
            {"expect": "Trail saved"},
            {"count": {"text": "Pine Ridge", "equals": 1}},
            {"count": {"text": "No saved trails", "equals": 0}},
        ]})

    def test_reject_invalid_shape_or_unverified_last_action(self):
        for plan in (
            None, [], {}, {"steps": None}, {"steps": "text"}, {"steps": []},
            {"steps": [{"expect": "Saved"}] * 101},
            {"steps": [{"expect": "Saved"}], "url": "https://example.invalid"},
            {"steps": [{"expect": "Details"}, {"tap": "Save trail"}]},
        ):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                validate_plan(plan)

    def test_reject_invalid_steps_even_before_valid_assertion(self):
        invalid = [
            None, [], {}, {"tap": "Save", "expect": "Saved"},
            {"input": "private"}, {"script": "anything"}, {"count": 1},
            {"count": {"text": "Saved"}}, {"count": {"equals": 1}},
            {"count": {"text": "Saved", "equals": 1, "selector": "*"}},
        ]
        for bad in (None, "", "  ", 1, True, ["label"], {"label": "Save"}, "x" * 161):
            invalid.extend([{"tap": bad}, {"expect": bad}, {"count": {"text": bad, "equals": 1}}])
        for bad in (-1, 1001, True, False, 1.0, "1", None):
            invalid.append({"count": {"text": "Saved", "equals": bad}})
        for step in invalid:
            with self.subTest(step=step), self.assertRaises(ValueError):
                validate_plan({"steps": [step, {"expect": "Still here"}]})


class PreviewBoundaryTests(unittest.TestCase):
    def test_imports_and_preview_help_without_site_packages(self):
        for args in (("-c", "import qa, preview_replay"), ("qa.py", "preview", "--help")):
            result = subprocess.run(
                [sys.executable, "-B", "-S", *args], cwd=SCRIPTS,
                capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=""),
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--plan", result.stdout)
        self.assertIn("--port", result.stdout)
        for option in ("--record", "--record-on-failure", "--step-delay"):
            self.assertIn(option, result.stdout)

    def test_recording_accepts_string_and_path_from_playwright(self):
        for path_type in (str, Path):
            with self.subTest(path_type=path_type), tempfile.TemporaryDirectory() as home:
                folder = Path(home)
                source = folder / "capture.webm"
                source.write_bytes(bytes.fromhex("1a45dfa3") + b"fixture")
                video = Mock()
                video.path.return_value = path_type(source)
                report = dict(mode="Phone", status="PASS", plan_digest="fixture", step_delay_ms=0)
                retain_video(video, folder, report)
                self.assertFalse(source.exists())
                self.assertTrue((folder / report["video"]).is_file())
                self.assertTrue((folder / report["manifest"]).is_file())

    def test_invalid_recording_flags_stop_before_browser_setup(self):
        plan = SCRIPTS.parent / "references/preview-pine-ridge.json"
        for options in (("--record", "--record-on-failure"), ("--step-delay", "-1"),
                        ("--step-delay", "10001"), ("--step-delay", "1.5")):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as home:
                result = subprocess.run(
                    [sys.executable, "-B", "-S", SCRIPTS / "qa.py", "preview",
                     "--port", "3000", "--plan", plan, *options],
                    cwd=home, capture_output=True, text=True, timeout=10,
                    env=dict(os.environ, HOME=home, PYTHONPATH=""),
                )
                self.assertEqual(result.returncode, 2)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(list(Path(home).rglob("report.json")))

    def test_invalid_plan_is_blocked_without_disclosing_ui_text(self):
        with tempfile.TemporaryDirectory() as home:
            plan = Path(home) / "plan.json"
            label = "private-label-must-not-appear"
            plan.write_text(json.dumps({"steps": [{"tap": label}]}))
            result = subprocess.run(
                [sys.executable, "-B", "-S", SCRIPTS / "qa.py", "preview",
                 "--port", "3000", "--plan", plan],
                cwd=home, capture_output=True, text=True, timeout=10,
                env=dict(os.environ, HOME=home, PYTHONPATH=""),
            )
            self.assertEqual(result.returncode, 2)
            self.assertNotIn(label, result.stdout + result.stderr)
            self.assertNotIn("Traceback", result.stdout + result.stderr)
            for report in Path(home).rglob("report.json"):
                self.assertNotIn(label, report.read_text())

    def test_missing_browser_dependency_and_invalid_port(self):
        plan = SCRIPTS.parent / "references/preview-pine-ridge.json"
        with tempfile.TemporaryDirectory() as home:
            for port in ("0", "65536", "3000"):
                result = subprocess.run(
                    [sys.executable, "-B", "-S", SCRIPTS / "qa.py", "preview",
                     "--port", port, "--plan", plan],
                    cwd=home, capture_output=True, text=True, timeout=10,
                    env=dict(os.environ, HOME=home, PYTHONPATH=""),
                )
                self.assertEqual(result.returncode, 2)
                self.assertIn("BLOCKED", result.stdout)
                self.assertNotIn("Traceback", result.stderr)
            reports = list(Path(home).rglob("report.json"))
            self.assertEqual(len(reports), 1)
            self.assertEqual(json.loads(reports[0].read_text())["status"], "BLOCKED")

    def test_preview_results_are_not_native_evidence(self):
        data = {"kind": "cloud-preview", "status": "PASS", "steps": []}
        with self.assertRaises(ValueError):
            evidence.summarize(data)
        with tempfile.TemporaryDirectory() as home:
            path = Path(home) / "report.json"
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                compare.read(path)
