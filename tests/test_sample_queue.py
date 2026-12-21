import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import sample_queue


class QueueTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cwd = Path(tmp.name)

    def run_adapter(self, *events):
        result = subprocess.run(
            [sys.executable, "-I", "-B", sample_queue.__file__],
            input="".join(json.dumps(event) + "\n" for event in events),
            cwd=self.cwd,
            text=True,
            capture_output=True,
            check=True,
            timeout=5,
        )
        return [json.loads(line) for line in result.stdout.splitlines()]

    def test_retry_and_duplicate_after_restart(self):
        item = dict(id="first", value=6)
        first = self.run_adapter(
            dict(op="enqueue", now=0, **item),
            dict(op="poll", now=0),
            dict(op="deliver", now=0, **item),
        )
        self.assertEqual(first, [{}, {"item": item}, {"ack": "first"}])
        retry = self.run_adapter(
            dict(op="poll", now=4),
            dict(op="poll", now=5),
            dict(op="deliver", now=5, **item),
            dict(op="inspect", now=5),
            dict(op="ack", now=5, id="first"),
        )
        self.assertEqual(
            retry,
            [
                {"item": None},
                {"item": item},
                {"ack": "first"},
                {"pending": [item], "saved": [item]},
                {},
            ],
        )
        self.assertEqual(
            self.run_adapter(dict(op="inspect", now=1800), dict(op="poll", now=1800)),
            [{"pending": [], "saved": [item]}, {"item": None}],
        )

    def test_ack_only_removes_matching_id(self):
        rows = self.run_adapter(
            dict(op="enqueue", now=0, id="a", value=6),
            dict(op="enqueue", now=0, id="b", value=8),
            dict(op="ack", now=0, id="a"),
            dict(op="ack", now=0, id="unknown"),
            dict(op="inspect", now=0),
        )
        self.assertEqual(rows[-1], {"pending": [{"id": "b", "value": 8}], "saved": []})
