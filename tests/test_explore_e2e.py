"""Exercise the JSON-lines CLI and ordinary replay against the same synthetic app."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

import qa
from ios import IOS


TEXT = "Synthetic42"
DEVICE = str(UUID(int=100))
APP = "org.example.trails"


class TrailApp(IOS):
    """Keep the real WDA driver from session launch through element binding and close."""

    def __init__(self):
        self.app, self.session, self.prefix = APP, None, ""
        self.active = None
        self.actions = []
        self.replace_on_lookup = False
        self.drop_click = False
        self.nodes = [
            dict(type=kind, label=label, rawIdentifier=key, isVisible=True,
                 isEnabled=key != "locked", isSelected=False, value="",
                 rect=dict(x=10, y=y, width=80, height=40))
            for kind, key, label, y in [
                ("TextField", "query", "Search", 10),
                ("Button", "north", "Trail", 60),
                ("Button", "south", "Trail", 110),
                ("Button", "locked", "Locked", 160),
            ]
        ]

    def _request(self, method, path, body=None):
        if path == "/status":
            return dict(sessionId=self.active, value={"ready": True, "ios": {"simulatorVersion": "1"}})
        if path == "/session" and method == "POST" and self.active is None:
            self.active = str(UUID(int=200))
            return dict(sessionId=self.active)
        prefix = f"/session/{self.active}"
        if method == "DELETE" and path == prefix:
            self.active = None
            return {"value": None}
        if self.active is None or not path.startswith(prefix + "/"):
            raise RuntimeError("Unexpected session")
        path = path[len(prefix):]
        if path == "/wda/activeAppInfo":
            return {"value": {"bundleId": self.app}}
        if path == "/appium/settings":
            return {"value": None}
        if path == "/source?format=json":
            return {"value": {"type": "Application", "children": self.nodes}}
        if path == "/elements":
            index, = [i for i, n in enumerate(self.nodes) if f"@y={n['rect']['y']} " in body["value"]]
            if self.replace_on_lookup:
                self.nodes[index]["rawIdentifier"] = "replacement"
            return {"value": [{"element-6066-11e4-a52e-4f735466cecf": str(UUID(int=index + 1))}]}
        if not path.startswith("/element/"):
            self.actions.append(path)  # A coordinate fallback must never go unnoticed.
            raise RuntimeError("Unexpected WDA action")
        _, _, uid, command = path.split("/", 3)
        node = self.nodes[UUID(uid).int - 1]
        if command.startswith("attribute/"):
            attr = command.split("/")[1]
            return {"value": node["rawIdentifier" if attr == "name" else attr]}
        self.actions.append((command, node["rawIdentifier"]))
        if command == "clear":
            node["value"] = ""
        elif command == "value":
            node["value"] = body["text"]
        elif command == "click":
            node["isSelected"] = not self.drop_click
        else:
            raise RuntimeError("Unexpected element action")
        return {"value": None}


class ExploreCLI(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.device = TrailApp()

    def invoke(self, *commands, plan=None, private=False, status="PASS"):
        output = io.StringIO()
        argv = ["qa.py", "ios", "--device", DEVICE, "--app", APP, "--no-screenshots"]
        argv += ["--plan", str(plan)] if plan else ["--explore"]
        if private:
            argv.append("--include-plan-text")

        def send():
            # Resolve references from actual CLI output, without predicting their format.
            for command in commands:
                last = json.loads(output.getvalue().splitlines()[-1])
                yield json.dumps(command(last) if callable(command) else command) + "\n"

        with patch.dict(os.environ, {"HOME": str(self.home)}), patch.object(sys, "argv", argv), \
                patch.object(sys, "stdin", send()), contextlib.redirect_stdout(output), \
                contextlib.redirect_stderr(output), patch("qa.connect", return_value=self.device):
            code = qa.main()
        self.assertEqual(code, {"PASS": 0, "BLOCKED": 2, "FAIL": 1}[status], output.getvalue())
        self.assertIsNone(self.device.active)
        reports = [p for p in self.home.rglob("report.json") if str(p.parent) in output.getvalue()]
        report_path, = reports
        report = json.loads(report_path.read_text())
        self.assertEqual((report["status"], report["cleanup_status"]), (status, "PASS"))
        self.assertNotIn(TEXT, output.getvalue())
        for path in report_path.parent.iterdir():
            self.assertEqual(path.suffix, ".json")
            if path.name != "plan.json" or not private:
                self.assertNotIn(TEXT, path.read_text())
        return report, report_path.with_name("plan.json")

    @staticmethod
    def tap(last):
        node, = last["nodes"]
        return {"tap": {"ref": node["ref"]}}

    @staticmethod
    def enter(last):
        node, = last["nodes"]
        return {"input": {"target": {"ref": node["ref"]}, "text": TEXT}}

    def test_export_reset_replay(self):
        report, plan = self.invoke(
            {"inspect": {"id": "query"}}, self.enter,
            {"inspect": {"id": "south"}}, self.tap,
            {"expectSelected": {"id": "south"}}, {"export": True}, private=True)
        self.assertEqual(json.loads(plan.read_text())["steps"], [
            {"input": {"target": {"id": "query"}, "text": TEXT}},
            {"tap": {"id": "south"}},
            {"expectSelected": {"id": "south"}},
        ])
        actions = [("clear", "query"), ("value", "query"), ("click", "south")]
        self.assertEqual(self.device.actions, actions)
        self.device = TrailApp()
        replay, masked = self.invoke(plan=plan)
        self.assertNotEqual(report["run_id"], replay["run_id"])
        self.assertEqual(report["events"], replay["events"])
        self.assertEqual(self.device.actions, actions)
        self.assertEqual(self.device.nodes[0]["value"], TEXT)
        self.assertIsNone(json.loads(masked.read_text())["steps"][0]["input"]["text"])

    def test_missing_selection_is_a_failed_assertion_without_click_retry(self):
        self.device.drop_click = True
        # Advance only the assertion polling clock to bound this negative control.
        with patch("assertions_ui.time") as clock:
            clock.monotonic.side_effect = range(0, 300, 31)
            report, plan = self.invoke(
                {"inspect": {"id": "south"}}, self.tap,
                {"expectSelected": {"id": "south"}}, {"export": True}, status="FAIL")
        self.assertEqual(self.device.actions, [("click", "south")])
        self.assertEqual(report["events"][-1]["result"], "FAIL")
        self.assertFalse(plan.exists())

    def test_duplicate_or_disabled_never_dispatches(self):
        for selector, reason in [({"label": "Trail"}, "Ambiguous"), ({"id": "locked"}, "Disabled")]:
            with self.subTest(selector=selector):
                report, plan = self.invoke({"tap": selector}, {"export": True}, status="BLOCKED")
                self.assertIn(reason, report["error"])
                self.assertEqual(self.device.actions, [])
                self.assertFalse(plan.exists())

    def test_ref_expires_and_fresh_inspection_recovers(self):
        def move(last):
            self.device.nodes[1]["rect"]["y"] += 5
            return self.tap(last)

        inspect = {"inspect": {"id": "north"}}
        report, plan = self.invoke(inspect, move, {"export": True}, status="BLOCKED")
        self.assertIn("Stale reference", report["error"])
        self.assertEqual(self.device.actions, [])
        self.assertFalse(plan.exists())
        self.invoke(inspect, self.tap, {"expectSelected": {"id": "north"}}, {"export": True})
        self.assertEqual(self.device.actions, [("click", "north")])

    def test_replacement_during_lookup_never_clicks_or_clears(self):
        self.device.replace_on_lookup = True
        for key, action in (("north", self.tap), ("query", self.enter)):
            with self.subTest(key=key):
                report, plan = self.invoke({"inspect": {"id": key}}, action, status="BLOCKED")
                self.assertIn("changed", report["error"])
                self.assertEqual(self.device.actions, [])
                self.assertFalse(plan.exists())

    def test_input_export_requires_opt_in_even_after_success(self):
        report, plan = self.invoke({"inspect": {"id": "query"}}, self.enter,
                                   {"expectEnabled": {"id": "query"}}, {"export": True},
                                   status="BLOCKED")
        self.assertIn("--include-plan-text", report["error"])
        self.assertEqual(self.device.nodes[0]["value"], TEXT)
        self.assertFalse(plan.exists())
