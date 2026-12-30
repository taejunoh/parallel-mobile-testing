import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "release_check.py"


class ReleaseChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.env = dict(os.environ, HOME=str(self.root), CODEX_HOME=str(self.root/'codex'))

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', SCRIPT, *args], cwd=self.root,
                              env=self.env, capture_output=True, text=True, timeout=20)

    def test_wrong_head_or_uncommitted_changes_block_before_integration(self):
        def git(*args):
            return subprocess.check_output(['git', '-c', 'user.email=qa@example.invalid',
                '-c', 'user.name=QA', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
                *args], cwd=self.root, env=self.env, text=True).strip()
        git('init','-q')
        tracked = self.root/'file'
        tracked.write_text('unchanged')
        git('add','file')
        git('commit','-qm','base')
        os.utime(tracked, (1000000, 1000000))
        index = self.root/'.git/index'
        prior = index.read_bytes(), index.stat().st_mtime_ns
        base = git('rev-parse','HEAD')
        self.assertEqual(self.cli('baseline','--base',base).returncode,0)
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns),prior)
        self.assertEqual(self.cli('baseline','--base',base[:8]).returncode,2)
        (self.root/'untracked').touch()
        self.assertEqual(self.cli('baseline','--base',base).returncode,2)
        git('add','untracked')
        git('commit','-qm','candidate')
        self.assertEqual(self.cli('baseline','--base',base).returncode,2)

    def test_discovery_requires_observed_read_and_valid_command(self):
        self.env['PATH'] = str(self.root)
        cli = self.root/'codex'
        cli.write_text('#!/bin/sh\n: > unexpected\n')
        cli.chmod(0o700)
        self.env['CODEX_HOME'] = str(self.root/'home')
        path = self.root/'home/skills/parallel-mobile-testing'
        path.mkdir(parents=True)
        (path/'SKILL.md').touch()
        result = self.cli('discovery','all')
        self.assertEqual(result.returncode,2)
        self.assertEqual(len(json.loads(result.stdout)['agents']),5)
        evidence = self.root/'evidence.json'
        record = dict(status='OBSERVED', read=True, skill='parallel-mobile-testing',
                      command='python3 -B "$S/scripts/qa.py" parallel --jobs 2 --matrix devices.json --no-screenshots')
        for change,code in [({},0),({'read':False},1),
                            ({'command':record['command'].replace(chr(34),chr(39))},1),({'command':'touch unexpected'},1),
                            ({'status':'AUTH_REQUIRED'},2),({'status':'UNSUPPORTED'},2)]:
            evidence.write_text(json.dumps({'codex':dict(record,**change)}))
            result = self.cli('discovery','codex','--evidence',evidence)
            self.assertEqual(result.returncode,code)
            self.assertNotIn('touch unexpected',result.stdout)
        self.assertFalse((self.root/'unexpected').exists())
