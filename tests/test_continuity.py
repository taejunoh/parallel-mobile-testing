import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import continuity


def radio():
    return dict(
        source="adapter", physical=True, clock="monotonic_ms", mode="radio",
        id="item-private", created_ms=27000, radio_off_ms=900, radio_on_ms=31500,
        samples=[[0, "connected"]] +
                [[t, "unreachable"] for t in range(1000, 31001, 1000)] +
                [[32000, "connected"]],
        deliveries=[[33000, "item-private"]],
        db=[[30000, []], [33500, ["item-private"]], [68500, ["item-private"]]],
    )


def background():
    return dict(
        source="adapter", physical=True, clock="monotonic_ms", mode="background",
        id="item-private", created_ms=1000,
        samples=[[0, "foreground"], [3000, "background"]] +
                [[t, "suspended"] for t in range(33000, 603001, 30000)] +
                [[605000, "foreground"]],
        deliveries=[[2000, "item-private"], [606000, "item-private"]],
        db=[[603000, []], [607000, ["item-private"]], [643000, ["item-private"]]],
    )


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "trace.json"

    def check(self, trace, expected="BLOCKED"):
        self.path.write_text(json.dumps(trace))
        report = continuity.check(self.path)
        self.assertEqual(report["status"], expected, report)
        self.assertNotIn("item-private", json.dumps(report))
        return report["cases"][0]

    def test_radio_and_background(self):
        for trace, ms in [(radio(), 30000), (background(), 600000)]:
            self.assertEqual(self.check(trace, "PASS")["observed_ms"], ms)

    def test_continuous_intervals(self):
        for make in (radio, background):
            trace = make()
            trace["samples"][5][1] = trace["samples"][0][1]
            self.check(trace)
            trace = make()
            del trace["samples"][4:7]
            self.check(trace)
            trace = make()
            trace["samples"][4][0] = trace["samples"][3][0]
            self.check(trace)
        trace = background()
        trace["samples"][-2][0] -= 1
        self.check(trace)
        self.check(dict(radio(), created_ms=25999))

    def test_missing_confirmation(self):
        for field in ("radio_off_ms", "radio_on_ms", "deliveries", "clock"):
            trace = radio()
            del trace[field]
            self.check(trace)
        self.check(dict(radio(), radio_on_ms=30000))
        self.check(dict(radio(), radio_off_ms=2500))
        self.check(dict(radio(), physical=1))
        self.check(dict(radio(), source="fixture"))
        self.check(dict(background(), clock="virtual"))
        self.check(dict(background(), deliveries=[[606000, "item-private"]]))
        self.check(dict(background(), deliveries=[[2000, "item-private"]]))

    def test_delivery_and_database(self):
        self.check(dict(radio(), deliveries=[[31000, "item-private"]]), "FAIL")
        self.check(dict(radio(), deliveries=[[33000, "unrelated"]]), "FAIL")
        for make in (radio, background):
            trace = make()
            trace["db"][0][1].append(trace["id"])
            self.check(trace, "FAIL")
            for rows in [[], ["unrelated"], ["item-private"] * 2]:
                trace = make()
                trace["db"][-1][1] = rows
                self.check(trace, "FAIL")
            trace = make()
            trace["db"][0][0] = 0
            self.check(trace)
        trace = radio()
        trace["db"][-1][0] -= 1
        self.check(trace)

    def test_contradictions_without_complete_logs(self):
        row = ["item-private"]
        cases = [
            (dict(radio(), db=[[30000, []], [33500, []], [100000, []]]), "row_never_saved"),
            (dict(radio(), db=[[30000, []], [33500, []], [68000, []]]), "row_never_saved"),
            (dict(radio(), deliveries=[], db=[[30000, []], [33500, row * 2], [68500, row]]),
             "duplicate_rows"),
            (dict(radio(), deliveries=[], db=[[30000, row], [33500, row], [68500, row]]),
             "premature_storage"),
            (dict(background(), deliveries=[[2000, "item-private"]],
                  db=[[300000, row], [607000, row], [643000, row]]), "premature_storage"),
            (dict(radio(), deliveries=[], db=[[32000, row], [33500, []], [68500, []]]),
             "row_disappeared"),
            (dict(radio(), deliveries=[], db=[[32000, ["other"]], [33500, []], [68500, []]]),
             "different_row_id"),
        ]
        for trace, reason in cases:
            self.assertEqual(self.check(trace, "FAIL")["reason"], reason)

    def test_missing_row_or_delivery_stays_blocked(self):
        trace = dict(radio(), db=[[30000, []], [33500, []], [67999, []]])
        self.assertEqual(self.check(trace)["reason"], "missing_saved_row")
        self.assertEqual(self.check(dict(radio(), deliveries=[]))["reason"], "missing_deliveries")

    def test_reject_malformed(self):
        for v in [None, False, True, -1, 1.4, float("inf"), "item-private", []]:
            self.check(dict(radio(), created_ms=v))
        for raw in ['{"id":1,"id":2}', "item-private", "9" * 10000]:
            self.path.write_text(raw)
            self.assertEqual(continuity.check(self.path)["status"], "BLOCKED")

    def test_cli(self):
        for code, trace in enumerate([background(), dict(radio(), deliveries=[[31000, "item-private"]]), {}]):
            self.path.write_text(json.dumps(trace))
            out = self.path.parent / str(code)
            p = subprocess.run(
                [sys.executable, "-B", continuity.__file__, "--evidence", self.path, "--out", out],
                capture_output=True,
            )
            self.assertEqual(p.returncode, code)
            self.assertNotIn(b"item-private", p.stdout + p.stderr)
            self.assertEqual(json.loads((out / "report.json").read_text())["status"],
                             ["PASS", "FAIL", "BLOCKED"][code])
