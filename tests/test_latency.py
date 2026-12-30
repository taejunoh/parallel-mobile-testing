import json
from pathlib import Path
import tempfile
import unittest

import latency


class LatencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        files = [Path(tmp.name) / str(i) for i in range(10)]
        self.groups = files[:5], files[5:]
        for i, path in enumerate(files):
            events = [dict(step=1, tap={"id":"open"}, result="TAPPED"),
                      dict(step=2, expectTransition={"from":{"id":"open"}, "to":{"id":"next"}},
                           result="MATCHED", tap_to_confirmation_ms=i+1)]
            path.write_text(json.dumps(dict(status="PASS", test_status="PASS", cleanup_status="PASS",
                run_id=f"{i:032x}", platform="ios", app="sample.app", os_version="27", build="42",
                device_key="a"*64, plan_digest="d"*64, usb=True, transport="shared-wda", events=events,
                capture_mode={"screenshots":False,"ui_text":False})))
        self.last = files[-1]
        self.original = self.last.read_text()

    def test_matched(self):
        self.assertEqual(latency.compare(*self.groups,1), {
            'before': {'median_ms':3,'p95_ms':5,'n':5},
            'after': {'median_ms':8,'p95_ms':10,'n':5}})
        self.assertEqual(latency.summarize(range(1,21))['p95_ms'],19)

    def test_mixed_or_failed_runs_block_whole_comparison(self):
        for key,value in [('build','43'),('device_key','b'*64),('os_version','unknown'),
                          ('plan_digest','a'*64),('run_id','0'*32),('cleanup_status','BLOCKED'),
                          ('status','FAIL'),('transport',None),('capture_mode',None),
                          ('usb',False), ('source','fixture'), ('cleanup_status','NOT_NEEDED')]:
            self.last.write_text(json.dumps(dict(json.loads(self.original), **{key:value})))
            with self.assertRaises(ValueError):
                latency.compare(*self.groups,1)

    def test_unconfirmed_or_mismatched_event(self):
        for patch in [{'tap_to_confirmation_ms':x} for x in (None,0,-1,True,float('nan'))] + [
                {'result':'FAIL'}, {'expectTransition':{'from':{'id':'open'},'to':{'id':'other'}}}]:
            row = json.loads(self.original)
            row['events'][1].update(patch)
            self.last.write_text(json.dumps(row))
            with self.assertRaises(ValueError):
                latency.compare(*self.groups,1)
        with self.assertRaises(ValueError):
            latency.compare([], [], 1)

    def test_matching_invalid_metadata_does_not_establish_conditions(self):
        for group in self.groups:
            for path in group:
                path.write_text(json.dumps(dict(json.loads(path.read_text()),
                    transport='unknown', usb='unknown', check_connection=True)))
        with self.assertRaises(ValueError):
            latency.compare(*self.groups, 1)
