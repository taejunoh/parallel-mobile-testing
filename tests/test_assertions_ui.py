"""Replay synthetic trees without touching drivers, devices or user data."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from assertions_ui import replay, validate


TAP = {"tap": {"id": "save"}}
START = {"id": "save", "x": 10, "y": 12}
DONE = {"label": "Saved"}
TRANSITION = {"expectTransition": {"from": {"id": "save"}, "to": DONE}}


class AssertionsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.driver = Mock()
        self.events = []

    def replay_steps(self, steps, screens, wait=0, **settings):
        plan = dict(persona="Tester", goal="Verify changed state", steps=steps, **settings)
        validate(plan)
        self.driver.visible_nodes.side_effect = screens
        return replay(self.driver, plan, self.folder, self.events, wait, no_screenshots=True)

    def test_stale_destination_never_counts_as_transition(self):
        with self.assertRaisesRegex(RuntimeError, "source"):
            self.replay_steps([TAP, TRANSITION], [[START, DONE], [DONE]])
        self.assertEqual(self.events[-1]["result"], "BLOCKED")
        self.driver.tap.assert_not_called()

    def test_missing_baseline_blocks_action_even_with_intervening_expectation(self):
        step = {"expectChanged": {"target": {"id": "field"}, "field": "value"}}
        with self.assertRaisesRegex(RuntimeError, "one target"):
            self.replay_steps([TAP, {"expect": DONE}, step], [[START]])
        self.driver.tap.assert_not_called()

    def test_transition_requires_departure_and_arrival(self):
        for after, expected in (([START], "FAIL"), ([START, DONE], "FAIL"),
                                ([{"id": "elsewhere"}], "FAIL"), ([DONE], "PASS")):
            with self.subTest(after=after):
                self.assertEqual(self.replay_steps([TAP, TRANSITION], [[START], after]), expected)

    def test_field_change_needs_stable_id_and_preserves_privacy(self):
        step = {"expectChanged": {"target": {"id": "field"}, "field": "value"}}
        old = {"id": "field", "value": "private-before"}
        new = {"id": "field", "value": "private-after"}
        for after, expected in (([new], "PASS"), ([old], "FAIL"), ([DONE], "FAIL")):
            with self.subTest(after=after):
                self.assertEqual(self.replay_steps([TAP, step], [[START, old], after]), expected)
        for after in ([old, new], [{"id": "field"}]):
            with self.assertRaisesRegex(RuntimeError, "one target"):
                self.replay_steps([TAP, step], [[START, old], after])
        self.assertNotIn("private", json.dumps(self.events))
        for path in self.folder.iterdir():
            self.assertNotIn("private", path.read_text())

    def test_search_field_shares_label_with_icon(self):
        target = {"label": "Search"}
        icon = dict(target, x=1, y=1)
        field = dict(target, x=2, y=2, value="")
        steps = [{"input": {"target": target, "text": "sample"}},
                 {"expectChanged": {"target": target, "field": "value"}}]
        self.assertEqual(self.replay_steps(steps, [[icon, field], [icon, dict(field, value="sample")]]),
                         "PASS")
        self.driver.enter_text.assert_called_once_with("label", "Search", "sample")
        self.driver.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
            self.replay_steps(steps, [[icon, field, dict(field, y=3)]])
        self.driver.enter_text.assert_not_called()
        with self.assertRaises(ValueError):
            validate(dict(persona="Tester", goal="Search", steps=steps), "android")

    def test_label_change_after_input(self):
        steps = [{"input": {"target": {"id": "field"}, "text": "sample"}},
                 {"expectChanged": {"target": {"id": "field"}, "field": "label"}}]
        self.assertEqual(self.replay_steps(steps, [[{"id": "field", "label": ""}],
                                                   [{"id": "field", "label": "sample"}]]), "PASS")
        self.driver.enter_text.assert_called_once_with("id", "field", "sample")
        self.assertNotIn("sample", json.dumps(self.events))

    def test_absence_and_visible_count(self):
        self.assertEqual(self.replay_steps([{"expectAbsent": DONE}], [[START]]), "PASS")
        self.assertEqual(self.replay_steps([{"expectAbsent": DONE}], [[DONE]]), "FAIL")
        for count, expected in ((0, "FAIL"), (1, "FAIL"), (2, "PASS")):
            step = {"expectCount": {"target": DONE, "count": count}}
            self.assertEqual(self.replay_steps([step], [[DONE, DONE]]), expected)

    def test_missing_tree_is_never_proof_of_absence(self):
        for step in ({"expectAbsent": DONE}, {"expectCount": {"target": DONE, "count": 0}}):
            for nodes in ([], [{"id": "", "label": "", "x": 11}]):
                with self.assertRaisesRegex(RuntimeError, "No readable"):
                    self.replay_steps([step], [nodes])

    @patch("assertions_ui.time.sleep")
    def test_transient_match_does_not_pass_and_action_is_not_repeated(self, sleep):
        screens = [[START], [DONE], [START], [DONE], [DONE]]
        self.assertEqual(self.replay_steps([TAP, TRANSITION], screens, timeoutSeconds=5), "PASS")
        self.assertEqual(self.driver.visible_nodes.call_count, 5)
        self.driver.tap.assert_called_once_with(10, 12)
        self.assertEqual(sleep.call_count, 3)

    @patch("assertions_ui.time.sleep")
    def test_stable_samples_require_same_changed_value(self, sleep):
        step = {"expectChanged": {"target": {"id": "status"}, "field": "label"}}
        screens = [[START, {"id": "status", "label": text}]
                   for text in ("old", "old", "pending", "saved", "saved")]
        self.assertEqual(self.replay_steps([TAP, step], screens, wait=5, stableSamples=2), "PASS")
        self.assertEqual(self.driver.visible_nodes.call_count, 5)
        self.driver.tap.assert_called_once()

    @patch("assertions_ui.time.sleep")
    def test_timeout_limits_polling(self, sleep):
        with patch("assertions_ui.time.monotonic", side_effect=[10, 10.9, 11.1]):
            status = self.replay_steps([{"expect": DONE}], [[START], [START]], timeoutSeconds=1)
        self.assertEqual(status, "FAIL")
        self.assertAlmostEqual(sleep.call_args.args[0], 0.1)

    def test_invalid_contracts_are_rejected_before_replay(self):
        for opts in ({"stableSamples": 0}, {"stableSamples": 6}, {"stableSamples": True},
                     {"timeoutSeconds": -1}, {"timeoutSeconds": 61}, {"timeoutSeconds": 1.1}):
            with self.assertRaises(ValueError):
                self.replay_steps([{"expect": DONE}], [], **opts)
        for steps in ([TRANSITION], [TAP, {"expectTransition": {"from": DONE, "to": DONE}}],
                      [TAP, {"expectChanged": {"target": DONE, "field": "label"}}],
                      [{"expectCount": {"target": DONE, "count": True}}],
                      [{"expectCount": {"target": DONE, "count": -1}}],
                      [{"expectAbsent": {"id": ""}}], [TAP]):
            with self.assertRaises(ValueError):
                self.replay_steps(steps, [])
        with self.assertRaises(ValueError):
            validate(dict(persona="A", goal="B", steps=[TAP, {"expectChanged": {
                "target": {"id": "result"}, "field": "value"}}]), "android")
        self.driver.visible_nodes.assert_not_called()
