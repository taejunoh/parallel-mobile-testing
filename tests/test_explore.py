import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import qa


class Device:
    def __init__(self):
        self.nodes = [{"id": "open", "label": "Private", "x": 12, "y": 34}]
        self.actions = []

    def launch(self):
        self.actions.append("launch")

    def visible_nodes(self):
        return self.nodes

    def tap(self, x, y):
        self.actions.append("tap")

    def enter_text(self, *args):
        self.actions.append("input")

    def close(self):
        self.actions.append("close")


class Exploration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.driver = Device()

    def session(self, *commands, **opts):
        job = dict(platform="android", device="emulator-5554", app="org.example",
                   plan=None, explore=True, **opts)
        stream = io.StringIO("".join(json.dumps(c) + "\n" for c in commands))
        with patch("explore.secrets.token_hex", return_value="session"), patch("qa.connect", return_value=self.driver), patch("sys.stdin", stream), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            result = qa.run_job(job, self.root, self.root)
        self.output = output.getvalue()
        self.files = "".join(p.read_text() for p in self.root.glob("*.json"))
        self.assertEqual(self.driver.actions[-1], "close")
        return result["status"]

    def test_export(self):
        status = self.session({"inspect": {"id": "open"}}, {"tap": {"ref": "session-1-1"}},
                              {"expect": {"id": "open"}}, {"export": True})
        self.assertEqual(status, "PASS")
        self.assertEqual(self.driver.actions, ["launch", "tap", "close"])
        plan = json.loads((self.root / "plan.json").read_text())
        qa.validate(plan, "android")
        self.assertEqual(plan["steps"][0], {"tap": {"id": "open"}})
        self.assertNotIn("Private", self.files + self.output)
        self.assertEqual([e["step"] for e in json.loads((self.root / "report.json").read_text())["events"]], [1, 2])

    def test_stale_reference(self):
        self.assertEqual(self.session({"inspect": {"id": "open"}}, {"inspect": {"id": "open"}},
                                      {"tap": {"ref": "session-1-1"}}), "BLOCKED")
        self.assertNotIn("tap", self.driver.actions)

    def test_moved_target(self):
        with patch.object(self.driver, "visible_nodes", side_effect=[
                self.driver.nodes, [dict(self.driver.nodes[0], x=99)]]):
            self.assertEqual(self.session({"inspect": {"id": "open"}}, {"tap": {"ref": "session-1-1"}}), "BLOCKED")
        self.assertNotIn("tap", self.driver.actions)

    def test_input_private(self):
        self.assertEqual(self.session({"input": {"target": {"id": "open"}, "text": "Demo42"}},
                                      {"expect": {"id": "open"}}, {"export": True}), "BLOCKED")
        self.assertNotIn("Demo42", self.files + self.output)
        self.assertFalse((self.root / "plan.json").exists())

    def test_no_incomplete_export(self):
        self.assertEqual(self.session({"tap": {"id": "open"}}, {"export": True}), "BLOCKED")
        self.assertFalse((self.root / "plan.json").exists())

    def test_ref_uses_native_dispatch(self):
        class Native(Device):
            def tap_selector(self, selector, node):
                self.actions.append(("native", selector, node))

        self.driver = Native()
        self.assertEqual(self.session({"inspect": {"id": "open"}}, {"tap": {"ref": "session-1-1"}},
                                      {"quit": True}), "INSPECTED")
        self.assertEqual(self.driver.actions[1], ("native", {"id": "open"}, self.driver.nodes[0]))

    def test_discovery_prefer_id(self):
        self.assertEqual(self.session({"inspect": True}, {"expect": {"ref": "session-1-1"}},
                                      {"export": True}, include_ui_text=True), "PASS")
        self.assertIn("Private", self.output)
        self.assertNotIn("Private", self.files)

    def test_private_export_opt_in(self):
        self.assertEqual(self.session({"input": {"target": {"id": "open"}, "text": "Demo42"}},
                                      {"expect": {"id": "open"}}, {"export": True},
                                      include_plan_text=True), "PASS")
        self.assertIn("Demo42", (self.root / "plan.json").read_text())
        self.assertNotIn("Demo42", (self.root / "report.json").read_text())

    def test_ref_passes_observation_to_input(self):
        class Field(Device):
            def enter_text(self, field, value, text, *, observed):
                self.actions.append(observed)
        self.driver = Field()
        self.assertEqual(self.session({"inspect": {"id": "open"}},
                                      {"input": {"target": {"ref": "session-1-1"}, "text": "Demo42"}},
                                      {"quit": True}), "INSPECTED")
        self.assertEqual(self.driver.actions[1], self.driver.nodes[0])
        self.assertNotIn("Demo42", self.files + self.output)

    def test_unknown_session_and_eof_close(self):
        self.assertEqual(self.session({"inspect": {"id": "open"}}, {"tap": {"ref": "other-1-1"}}), "BLOCKED")
        self.assertEqual(self.session({"inspect": True}), "BLOCKED")
        self.assertNotIn("tap", self.driver.actions)
        self.assertNotIn("ref", self.output)
