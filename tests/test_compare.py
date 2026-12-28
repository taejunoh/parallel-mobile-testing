from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qa

import compare


def report(status="PASS", **changes):
    return dict(dict(status=status, test_status=status, cleanup_status="PASS",
                     platform="ios", app="org.private", device_key="a" * 64,
                     plan_digest="b" * 64, build="1", os_version="18.0"), **changes)


class CompareTests(unittest.TestCase):
    def run_cli(self, before, after, code):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("before", "after")]
            for path, data in zip(paths, (before, after)):
                path.write_text(json.dumps(data))
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(compare.main(list(map(str, paths))), code)
            self.assertNotIn("private", out.getvalue())
            self.assertNotIn("a" * 64, out.getvalue())
            return json.loads(out.getvalue())

    def test_directions_and_build(self):
        for old, new, result, code in (
                ("PASS", "FAIL", "REGRESSION", 1), ("FAIL", "PASS", "IMPROVED", 0),
                ("FAIL", "FAIL", "STABLE", 0), ("PASS", "PASS", "STABLE", 0)):
            row = self.run_cli(report(old), report(new, build="2"), code)["comparisons"][0]
            self.assertEqual((row["result"], row["changed"]), (result, ["build"]))

    def test_incomparable(self):
        for field, value in (("plan_digest", "c" * 64), ("device_key", "d" * 64),
                             ("os_version", "18.1"), ("platform", "android")):
            new = report("FAIL", **{field: value})
            row = self.run_cli(report(), new, 2)["comparisons"][0]
            self.assertEqual(row["result"], "CONDITIONS_CHANGED")
            self.assertEqual(row["changed"], [field])
        for key in ("build", "os_version", "device_key", "plan_digest"):
            new = report("FAIL")
            del new[key]
            self.assertEqual(self.run_cli(report(), new, 2)["counts"], {"INSUFFICIENT_METADATA": 1})
        for new in (report("BLOCKED"), report("FAIL", cleanup_status="BLOCKED"), report("READY")):
            self.assertEqual(self.run_cli(report(), new, 2)["counts"], {"BLOCKED": 1})

    def test_matrix_order_and_unmatched(self):
        a = report(report="01-ios/report.json")
        b = report("FAIL", report="02-ios/report.json", device_key="c" * 64)
        before = dict(status="FAIL", runs=[a, b])
        after = dict(status="PASS", runs=[dict(b, status="PASS", test_status="PASS"), a])
        result = self.run_cli(before, after, 0)
        self.assertEqual(result["counts"], {"STABLE": 1, "IMPROVED": 1})
        self.assertEqual(result["comparisons"][0]["latest"], 2)
        self.assertEqual(self.run_cli(before, report(), 2)["counts"], {"STABLE": 1, "UNMATCHED": 1})

    def test_serialized_plans_and_ambiguity(self):
        a = report(report="01-ios/report.json")
        b = report(report="02-ios/report.json", plan_digest="c" * 64)
        runs = dict(status="PASS", runs=[a, b])
        result = self.run_cli(runs, dict(status="PASS", runs=[b, a]), 0)
        self.assertEqual(result["counts"], {"STABLE": 2})
        duplicate = dict(status="PASS", runs=[a, dict(a, report="02-ios/report.json")])
        self.assertEqual(self.run_cli(duplicate, duplicate, 2)["counts"], {"UNMATCHED": 4})

    @patch("qa.connect")
    @patch("qa.replay", side_effect=["PASS", "FAIL"])
    def test_runner_matrix_to_single(self, replay, connect):
        job = dict(platform="android", device="emulator-5554", app="org.private",
                   build="1", os_version="14", plan={"persona": "Visitor", "goal": "Check",
                   "steps": [{"expect": {"id": "ready"}}]})
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first, second = root / "matrix", root / "single"
            first.mkdir()
            second.mkdir()
            qa.parallel([job], 1, first, root)
            qa.run_job(dict(job, build="2"), second, root)
            result = compare.compare(compare.read(first / "report.json"), compare.read(second / "report.json"))
            self.assertEqual(result["counts"], {"REGRESSION": 1})
            self.assertEqual(result["comparisons"][0]["changed"], ["build"])

    def test_invalid_links_and_status(self):
        for path in ("../private", "/private/report.json", "01-android/report.json", None):
            self.assertIn("error", self.run_cli(report(), dict(status="PASS", runs=[report(report=path)]), 2))
        for data in ([], {}, {"runs": [], "status": "PASS"}, report("private")):
            self.assertIn("error", self.run_cli(data, report(), 2))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "input"
            path.write_text(json.dumps(report()))
            link = path.with_name("link")
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                compare.read(link)
