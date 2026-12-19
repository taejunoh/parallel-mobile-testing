import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class InstallerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(os.environ, HOME=tmp.name)
        for key in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
            self.env.pop(key, None)

    def install(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "install.py", *args],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result.stderr

    def target(self, agent):
        return self.home / f".{agent}" / "skills" / "parallel-mobile-testing"

    def test_all_and_check(self):
        self.install("--check", "all", status=1)
        self.assertFalse(list(self.home.iterdir()))
        self.install("all")
        for agent in ("codex", "claude", "gemini", "grok"):
            target = self.target(agent)
            self.assertEqual((target / "SKILL.md").read_bytes(),
                             (ROOT / "skills/parallel-mobile-testing/SKILL.md").read_bytes())
            self.assertTrue((target / "scripts/qa.py").is_file())
            self.assertFalse(list(target.rglob("__pycache__")))
        self.install("all", "--check")
        self.install("all")

    def test_custom_roots(self):
        self.env.update(CODEX_HOME=str(self.home / "a"), CLAUDE_CONFIG_DIR=str(self.home / "b"))
        self.install("codex", "claude")
        self.assertEqual(set(self.home.iterdir()), {self.home / "a", self.home / "b"})
        for name in ("a", "b"):
            self.assertTrue((self.home / name / "skills/parallel-mobile-testing/SKILL.md").is_file())

    def test_conflict_prevents_all_writes(self):
        self.install("grok")
        skill = self.target("grok") / "SKILL.md"
        skill.write_text("changed")
        self.assertIn("move it aside", self.install("all", status=1))
        self.assertEqual(skill.read_text(), "changed")
        self.assertFalse(self.target("codex").exists())
        self.install("grok", "--check", status=1)

    def test_refuses_symlink(self):
        target = self.target("gemini")
        target.parent.mkdir(parents=True)
        other = self.home / "other"
        other.mkdir()
        target.symlink_to(other)
        self.install("gemini", status=1)
        self.assertEqual(list(other.iterdir()), [])
