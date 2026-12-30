import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import qa
from assertions_ui import replay


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.broker = self.root / 'broker'
        self.lease = self.root / 'exclusive'
        self.lease.touch()
        self.now = 0
        self.calls = 0

    def invoke(self, *args):
        def sleep(delay):
            self.now += delay
        with patch('ios.shared_runner', return_value=self.broker), \
                patch('qa.time.monotonic', side_effect=lambda: self.now), \
                patch('qa.time.sleep', side_effect=sleep), patch('qa.subprocess.run') as run, \
                patch.dict(os.environ, {'HOME':str(self.root)}, clear=True), \
                patch.object(sys, 'argv', ['qa.py','ios','--shared-wda','--device',
                             '12345678-1234567890abcdef','--check-connection',*args]), \
                contextlib.redirect_stdout(io.StringIO()):
            run.return_value = Mock(stderr=b'Another project is using WDA', returncode=1)
            result = qa.main()
            self.calls = run.call_count
            return result

    def test_timeout_never_starts_broker(self):
        with self.lease.open() as handle:
            qa.fcntl.flock(handle, qa.fcntl.LOCK_EX)
            self.assertEqual(self.invoke('--wait-ready','3'), 2)
            self.assertEqual((self.calls,self.now), (0,3))

    def test_release_then_race_never_relaunches(self):
        with patch('qa.fcntl.flock', side_effect=[BlockingIOError(),None]):
            self.assertEqual(self.invoke('--wait-ready','5'), 2)
            self.assertGreater(self.now,0)
            self.assertEqual(self.calls,1)

    def test_invalid_budget(self):
        for bad in ('-1','301','1.5'):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.invoke('--wait-ready',bad)

    def test_android_contention_before_connect(self):
        job = dict(platform='android', device='PHONE123', app='org.example',
                   transport='wireless', plan=None, wait_ready=1, no_screenshots=True)
        with patch('qa.connect') as connect, qa.exclusive(self.root, job['device']), \
                patch('qa.time.monotonic', side_effect=[0,0,2,2]), patch('qa.time.sleep'):
            report = qa.run_job(job, self.root, self.root)
            self.assertEqual(report['status'],'BLOCKED')
            connect.assert_not_called()


class TimingTests(unittest.TestCase):
    def test_only_adjacent_confirmed_transition_is_timed(self):
        start = {'id':'open','x':1,'y':2}
        end = {'id':'title'}
        change = {'expectTransition':{'from':{'id':'open'},'to':end}}
        for check, screen, status in [(change,end,'PASS'), (change,start,'FAIL'), ({'expect':end},end,'PASS')]:
            driver = Mock()
            driver.visible_nodes.side_effect = [[start],[screen]]
            events = []
            plan = {'steps':[{'tap':{'id':'open'}},check]}
            with tempfile.TemporaryDirectory() as folder, patch('assertions_ui.time.monotonic_ns',
                    side_effect=[1000000,4000000]):
                self.assertEqual(replay(driver,plan,Path(folder),events,wait=0,no_screenshots=True),status)
            if status=='PASS' and check==change:
                self.assertEqual(events[-1]['tap_to_confirmation_ms'],3)
            else:
                self.assertNotIn('tap_to_confirmation_ms',events[-1])
