import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from evidence import main


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "summary"

    def run_reports(self, *reports):
        args = []
        for i, data in enumerate(reports):
            path = self.root / f"private-{i}.json"
            if data is not None:
                path.write_text(json.dumps(data))
            args.append(str(path))
        with contextlib.redirect_stdout(io.StringIO()):
            code = main(args + ["--out", str(self.out)])
        for file in self.out.iterdir():
            self.assertNotIn("private", file.read_text())
        return code, json.loads((self.out / "report.json").read_text())

    def test_sanitized(self):
        inputs = [
            dict(
                kind="virtual",
                source=s,
                cases=[dict(status="PASS", data="private")],
                status="PASS",
            )
            for s in ["adapter", "fixture"]
        ]
        inputs += [
            dict(
                physical=real,
                phases=[dict(status="PASS", test="private")],
                status="PASS",
            )
            for real in [True, False]
        ]
        code, data = self.run_reports(*inputs)
        self.assertEqual(code, 0)
        self.assertEqual(
            [r["environment"] for r in data["inputs"]],
            ["virtual", "virtual", "physical", "simulator"],
        )

    def test_mixed_and_single(self):
        job = dict(
            platform="android",
            status="PASS",
            device="emulator-5554",
            events=[dict(result="MATCHED")],
        )
        usb = dict(job, usb=True, device="private")
        matrix = dict(runs=[job, dict(usb, status="FAIL")], status="FAIL")
        code, data = self.run_reports(job, usb, matrix)
        self.assertEqual(code, 1)
        self.assertEqual(
            [r["environment"] for r in data["inputs"]],
            ["emulator", "physical", "mixed"],
        )

    def test_unknown_or_contradictory(self):
        code, data = self.run_reports(
            None,
            [],
            dict(physical=True, phases=[], status="PASS"),
            dict(runs=[dict(platform="ios", status="FAIL")], status="PASS"),
            dict(platform="ios", status="PASS", events=[]),
            dict(
                kind="virtual",
                source="private",
                cases=[dict(status="PASS")],
                status="PASS",
            ),
        )
        self.assertEqual(code, 2)
        self.assertTrue(all(r["status"] == "BLOCKED" for r in data["inputs"]))

    def test_inspection_is_not_a_pass(self):
        code, data = self.run_reports(
            dict(platform="ios", status="INSPECTED", device="private")
        )
        self.assertEqual(code, 2)
        self.assertEqual(data["status"], "INSPECTED")

    def test_existing_output_preserved(self):
        self.out.mkdir()
        sentinel = self.out / "report.md"
        sentinel.write_text("keep")
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            main(["missing", "--out", str(self.out)])
        self.assertEqual(sentinel.read_text(), "keep")
