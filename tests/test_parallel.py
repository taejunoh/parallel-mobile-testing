import json
import tempfile
import unittest
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from qa import parallel, read_matrix, validate, replay


class MatrixTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.plan = {
            "goal": "Filter rows",
            "persona": "Visitor",
            "steps": [
                {"scroll": "down"},
                {"input": {"target": {"id": "query"}, "text": "Finch 42"}},
                {"expect": {"label": "Result Finch 42"}},
            ],
        }
        self.rows = [
            {
                "platform": "android",
                "device": "emulator-5554",
                "app": "org.example",
                "plan": "check.json",
            },
            {
                "platform": "ios",
                "device": "ABCD1234-5678-90AB-CDEF-1234567890AB",
                "app": "org.example",
                "plan": "check.json",
            },
        ]

    def jobs(self):
        path = self.folder / "jobs.json"
        path.write_text(json.dumps(self.rows))
        (self.folder / "check.json").write_text(json.dumps(self.plan))
        return read_matrix(path)

    def test_duplicates(self):
        self.rows.append(
            dict(self.rows[1], device=self.rows[1]["device"].lower(), port=8200)
        )
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.jobs()
        self.rows[-1].update(device="EBCD1234-5678-90AB-CDEF-1234567890AB", port=8100)
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.jobs()

    def test_preflight(self):
        for bad in ("", " ", "A\n", "a;b", "한글", "X" * 129):
            self.plan["steps"][1]["input"]["text"] = bad
            with self.assertRaises(ValueError):
                self.jobs()
        self.plan["steps"][0]["scroll"] = "left"
        with self.assertRaisesRegex(ValueError, "Scroll"):
            validate(self.plan, "ios")

    @patch("qa.time.sleep")
    def test_operations(self, sleep):
        driver = Mock()
        driver.snapshot.return_value = (b"png", [{"id": "query"}, {"label": "Result Finch 42"}])
        events = []
        self.assertEqual(replay(driver, self.plan, self.folder, events), "PASS")
        driver.scroll.assert_called_once_with("down")
        driver.enter_text.assert_called_once_with("id", "query", "Finch 42")
        self.assertNotIn("text", events[1]["input"])

    @patch("qa.connect")
    @patch("qa.replay")
    def test_concurrent_and_isolated(self, replay_mock, connect_mock):
        both_running = Barrier(2, timeout=5)

        def act(driver, plan, folder, events, *, include_ui_text, no_screenshots):
            self.assertFalse(no_screenshots)
            self.assertFalse(include_ui_text)
            both_running.wait()
            return "PASS" if folder.name.endswith("ios") else "FAIL"

        replay_mock.side_effect = act
        result = parallel(self.jobs(), 2, self.folder, self.folder)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual([row["status"] for row in result["runs"]], ["FAIL", "PASS"])
        for row in result["runs"]:
            self.assertTrue((self.folder / row["report"]).is_file())

    @patch("qa.connect")
    @patch("qa.replay", return_value="PASS")
    def test_blocked_device_allows_other_run(self, replay_mock, connect_mock):
        def connect(job):
            if job["platform"] == "ios":
                raise RuntimeError("No WDA")
            return Mock()

        connect_mock.side_effect = connect
        result = parallel(self.jobs(), 2, self.folder, self.folder)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual([row["status"] for row in result["runs"]], ["PASS", "BLOCKED"])
