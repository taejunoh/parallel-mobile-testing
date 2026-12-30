"""Exercise the installer against real, disposable local Git history and agent homes."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
NAME = "parallel-mobile-testing"


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.home),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.repo = self.base / "repo"
        self.src = self.repo / "skills" / NAME
        self.src.mkdir(parents=True)
        for filename in ("install.py", "upgrade.py"):
            if (ROOT / filename).exists():
                shutil.copy(ROOT / filename, self.repo)
        (self.src / "SKILL.md").write_text("Original")
        (self.src / "tool.py").write_text("x = 1")
        self.git("init", "-q")
        self.record()
        self.cli("all")
        self.codex = self.home / ".codex/skills" / NAME
        self.claude = self.home / ".claude/skills" / NAME
        (self.src / "new.md").write_text("New")
        (self.src / "SKILL.md").write_text("Updated")
        self.record()

    def git(self, *args):
        subprocess.run(["git", "-c", "user.email=test@example.invalid", "-c", "user.name=QA", *args],
                       check=True, cwd=self.repo, env=self.env, capture_output=True)

    def record(self):
        self.git("add", "skills")
        self.git("commit", "-qm", "Fixture")

    def cli(self, *args, code=0, inject=None):
        command = ["-c", inject] if inject else ["install.py"]
        result = subprocess.run([sys.executable, "-B", *command, *args], cwd=self.repo,
                                text=True, env=self.env, capture_output=True)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_upgrade_all_dry_run_and_recover(self):
        before = list(self.home.rglob("*"))
        self.assertIn("upgrade", self.cli("--upgrade", "--dry-run", "all"))
        self.assertEqual(before, list(self.home.rglob("*")))
        self.assertEqual((self.codex / "SKILL.md").read_text(), "Original")
        log = self.cli("--upgrade", "all")
        self.cli("--check", "all")
        self.assertEqual((self.codex / "new.md").read_text(), "New")
        token = re.search(r"--restore ([0-9a-f]{32})", log)[1]
        self.cli("--restore", token, "all")
        self.cli("--restore", token, "all")
        self.assertEqual((self.codex / "SKILL.md").read_text(), "Original")
        self.assertFalse((self.claude / "new.md").exists())

    def test_reviewed_override_and_unknown_conflict(self):
        local = self.claude / "tool.py"
        local.write_text("x = 42")
        digest = hashlib.sha256(local.read_bytes()).hexdigest()
        keep = "claude:tool.py=" + digest
        self.cli("--upgrade", "all", code=1)
        self.cli("--upgrade", "--keep", "claude:../tool.py=" + digest, "all", code=1)
        self.cli("--upgrade", "--keep", "claude:tool.py=" + "0" * 64, "all", code=1)
        self.assertFalse((self.codex / "new.md").exists())
        self.cli("--upgrade", "--keep", keep, "all")
        self.cli("--check", "--keep", keep, "all")
        self.assertEqual(local.read_text(), "x = 42")
        self.assertEqual((self.codex / "tool.py").read_text(), "x = 1")

    def test_foreign_file_link_and_invalid_source_block_every_agent(self):
        extra = self.claude / "foreign.md"
        extra.write_text("mine")
        self.cli("--upgrade", "all", code=1)
        extra.unlink()
        extra.symlink_to(self.codex / "SKILL.md")
        self.cli("--upgrade", "all", code=1)
        extra.unlink()
        (self.src / "tool.py").write_text("if (")
        self.cli("--upgrade", "all", code=1)
        self.assertFalse((self.codex / "new.md").exists())

    def test_restore_preserves_later_edits(self):
        token = re.search(r"--restore ([0-9a-f]{32})", self.cli("--upgrade", "all"))[1]
        (self.claude / "tool.py").write_text("x = 123")
        self.cli("--restore", token, "all", code=1)
        self.assertEqual((self.claude / "tool.py").read_text(), "x = 123")
        self.assertTrue((self.codex / "new.md").exists())

    def test_injected_interruption_rolls_back(self):
        self.cli("--upgrade", "all", inject="""
import install, upgrade
exchange = upgrade.exchange
def fail(a, b):
    if '.claude' in a.parts:
        raise OSError('interrupted')
    exchange(a, b)
upgrade.exchange = fail
try:
    install.main()
except OSError as exc:
    assert str(exc) == 'interrupted'
else:
    raise AssertionError('expected injected failure')
""")
        self.assertEqual((self.codex / "SKILL.md").read_text(), "Original")
        self.assertFalse((self.codex / "new.md").exists())

    def test_killed_between_agents_can_be_restored(self):
        log = self.cli("--upgrade", "all", code=73, inject="""
import os, install, upgrade
exchange = upgrade.exchange
def stop(a, b):
    exchange(a, b)
    os._exit(73)
upgrade.exchange = stop
install.main()
""")
        self.assertTrue((self.codex / "new.md").exists())
        token = re.search(r"--restore ([0-9a-f]{32})", log)[1]
        self.cli("--restore", token, "all")
        self.assertFalse((self.codex / "new.md").exists())
        self.assertFalse((self.claude / "new.md").exists())

    def test_conflicting_upstream_edit_and_synthetic_mix_are_rejected(self):
        # Both files must belong to the same release, even when their bytes are familiar.
        (self.codex / "SKILL.md").write_text("Updated")
        self.cli("--upgrade", "codex", code=1)
        (self.codex / "SKILL.md").write_text("Original")
        (self.src / "tool.py").write_text("x = 2")
        self.record()
        (self.codex / "tool.py").write_text("x = 42")
        keep = "codex:tool.py=" + hashlib.sha256(b"x = 42").hexdigest()
        self.cli("--upgrade", "--keep", keep, "codex", code=1)
        self.assertEqual((self.codex / "tool.py").read_text(), "x = 42")

    def test_missing_agent_and_redirected_backup_root_never_write(self):
        self.env["CODEX_HOME"] = str(self.home / "missing")
        self.cli("--upgrade", "all", code=1)
        self.assertFalse((self.claude / "new.md").exists())
        del self.env["CODEX_HOME"]
        redirected = self.base / "redirected"
        redirected.mkdir()
        (self.home / ".claude/.parallel-mobile-testing-backups").symlink_to(redirected)
        self.cli("--upgrade", "all", code=1)
        self.assertEqual(list(redirected.iterdir()), [])
        self.assertFalse((self.codex / "new.md").exists())

    def test_restore_missing_member_blocks_whole_group(self):
        token = re.search(r"--restore ([0-9a-f]{32})", self.cli("--upgrade", "codex"))[1]
        self.cli("--restore", token, "codex", "claude", code=1)
        self.assertTrue((self.codex / "new.md").exists())

    def test_overlapping_custom_roots(self):
        self.env["CLAUDE_CONFIG_DIR"] = str(self.codex / "nested")
        self.cli("claude")
        self.assertIn("Overlapping", self.cli("--upgrade", "codex", "claude", code=1))
        self.env["CLAUDE_CONFIG_DIR"] = str(self.home / ".codex")
        self.assertIn("Overlapping", self.cli("--upgrade", "codex", "claude", code=1))

    def test_another_upgrade_holds_directory_lock(self):
        import fcntl
        fd = os.open(self.claude.parent, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertIn("Another installer", self.cli("--upgrade", "all", code=1))
        self.assertFalse((self.codex / "new.md").exists())

    def test_upgrade_requires_bundled_files_match_head(self):
        self.cli("--upgrade", "all")
        (self.src / "SKILL.md").write_text("Original")
        (self.src / "new.md").unlink()
        self.assertIn("HEAD", self.cli("--upgrade", "codex", code=1))
        self.assertEqual((self.codex / "SKILL.md").read_text(), "Updated")
        self.assertTrue((self.codex / "new.md").exists())

    def test_upgrade_matches_only_packaged_files(self):
        for path in (".internal/secret.md", "other.txt", "sample.pyc", "__pycache__/private.py"):
            file = self.src / path
            file.parent.mkdir(exist_ok=True)
            file.write_text("opaque")
        self.record()
        self.cli("--upgrade", "codex")
        self.cli("--check", "codex")
        self.assertFalse((self.codex / ".internal").exists())

    def test_restore_requires_exact_backup_tree(self):
        token = re.search(r"--restore ([0-9a-f]{32})", self.cli("--upgrade", "all"))[1]
        backup = self.home / ".codex/.parallel-mobile-testing-backups" / token / "tree"
        folder = backup / "__pycache__"
        folder.mkdir()
        self.cli("--restore", token, "all", code=1)
        (folder / "personal.md").write_text("private")
        self.cli("--restore", token, "all", code=1)
        shutil.rmtree(folder)
        tool = backup / "tool.py"
        old_mode = tool.stat().st_mode & 0o777
        tool.chmod(0o777)
        self.cli("--restore", token, "all", code=1)
        self.assertTrue((self.codex / "new.md").exists())
        tool.chmod(old_mode)
        self.cli("--restore", token, "all")
        self.assertFalse((self.codex / "new.md").exists())
