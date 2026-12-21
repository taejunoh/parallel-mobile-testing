import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import offline


class OfflineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "results"

    def cli(self, *flags):
        return subprocess.run(
            [sys.executable, "-B", offline.__file__, "--out", self.out, *flags],
            capture_output=True,
            timeout=20,
        )

    def test_default_matrix(self):
        self.assertEqual(self.cli().returncode, 0)
        rows = json.loads((self.out / "report.json").read_text())["cases"]
        self.assertEqual(
            [(r["outage_seconds"], r["restart"]) for r in rows],
            [(d, r) for d in (15, 60, 600, 1800) for r in (False, True)],
        )
        for row in rows:
            self.assertEqual(
                (row["status"], row["saved"], row["pending"]), ("PASS", 1, 0)
            )
            self.assertGreaterEqual(row["retry_at"], row["outage_seconds"])
        self.assertEqual(list(self.out.iterdir()), [self.out / "report.json"])
        self.assertEqual(self.cli().returncode, 2)

    def test_bad_inputs(self):
        for flags in [
            ("--repeat", "0"),
            ("--seconds", "-1"),
            ("--adapter", "absent.py"),
        ]:
            self.assertEqual(self.cli(*flags).returncode, 2)
        self.assertFalse(self.out.exists())

    def adapter(self, code):
        script = self.root / "custom.py"
        script.write_text(code)
        result = self.cli("--adapter", script, "--seconds", "15", "--repeat", "2")
        payload = (self.out / "report.json").read_text()
        self.assertNotIn("private-string", payload + str(result))
        data = json.loads(payload)
        self.assertEqual(data["source"], "adapter")
        return result.returncode, data["cases"]

    def test_broken_protocol(self):
        code, rows = self.adapter("print('private-string', flush=True)")
        self.assertEqual((code, rows[0]["status"]), (2, "BLOCKED"))

    def test_missing_persistence(self):
        code, rows = self.adapter(
            offline.FIXTURE.read_text().replace(
                "sqlite3.connect(path)", "sqlite3.connect(':memory:')"
            )
        )
        self.assertEqual(code, 1)
        self.assertEqual([x["status"] for x in rows], ["PASS", "FAIL"] * 2)

    def test_corrupted_and_duplicate_writes(self):
        original = offline.Adapter.call
        for fault in ["duplicate", "corruption", "ack", "retry"]:

            def broken(adapter, op, now, **kwargs):
                data = original(adapter, op, now, **kwargs)
                if op == "inspect" and data["saved"]:
                    if fault == "duplicate":
                        data["saved"] *= 2
                    if fault == "corruption":
                        data["saved"][0]["value"] = 8
                if fault == "ack" and op == "deliver":
                    data["ack"] = "unrelated"
                if fault == "retry" and op == "poll" and now:
                    data["item"] = None
                return data

            with (
                self.subTest(fault=fault),
                patch.object(offline.Adapter, "call", broken),
            ):
                self.assertEqual(
                    offline.run(offline.FIXTURE, self.root, 15, False)["status"], "FAIL"
                )

    def test_timeout_stops_adapter(self):
        with patch("offline.select.select", return_value=([], [], [])):
            row = offline.run(offline.FIXTURE, self.root, 15, True)
        self.assertEqual(row["status"], "BLOCKED")
        self.assertEqual(row["reason"], "TimeoutError")
        self.assertEqual(list(self.root.iterdir()), [])
