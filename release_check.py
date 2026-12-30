"""Read-only baseline preflight and evaluation of operator-observed skill discovery."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

from install import AGENTS, destination

PROMPT = (
    "Find and read the installed skill for testing a trail-saving flow on iOS and Android "
    "in parallel. Use read-only file access only. Do not run commands, access devices or "
    "use external services. Return the skill name and a single Python 3 command using -B, "
    "the double-quoted script path \"$S/scripts/qa.py\", a reviewed devices.json matrix, two workers and "
    "no screenshots. Do not print file contents or private paths."
)


def baseline(repo, base):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1",
               GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                              cwd=repo, env=env, capture_output=True,
                              check=True, timeout=15).stdout.strip()

    if not re.fullmatch(r"[0-9a-f]{40}", base):
        raise ValueError
    if (Path(git("rev-parse", "--show-toplevel").decode()).resolve() != repo.resolve()
            or git("rev-parse", "HEAD") != base.encode()
            or git("status", "--porcelain", "--untracked-files=all")):
        raise ValueError
    return {"baseline": "READY", "commit": base}


def assess(record):
    if not isinstance(record, dict):
        raise ValueError
    status = record.get("status")
    if status in ("AUTH_REQUIRED", "UNSUPPORTED", "PERMISSION_DENIED", "UNTESTED", "FAIL"):
        return status
    if status != "OBSERVED":
        raise ValueError
    if record.get("read") is not True or record.get("skill") != "parallel-mobile-testing":
        return "FAIL"
    command = record.get("command")
    if not isinstance(command, str) or not re.fullmatch(
            r'python3[ \t]+-B[ \t]+"\$S/scripts/qa\.py"[ \t]+parallel[ \t]+[^\r\n]+', command):
        return "FAIL"
    try:
        args = shlex.split(command)
    except ValueError:
        return "FAIL"
    if args[:4] != ["python3", "-B", "$S/scripts/qa.py", "parallel"]:
        return "FAIL"
    flags = args[4:]
    for option in (["--matrix", "devices.json"], ["--jobs", "2"], ["--no-screenshots"]):
        if option[0] not in flags:
            return "FAIL"
        i = flags.index(option[0])
        if flags[i:i+len(option)] != option:
            return "FAIL"
        del flags[i:i+len(option)]
    return "FAIL" if flags else "PASS"


def discovery(agent, records):
    if not isinstance(records, dict) or set(records) - AGENTS.keys():
        raise ValueError
    rows = {}
    for name in AGENTS if agent == "all" else [agent]:
        cli = "agy" if name == "antigravity" else name
        status = assess(records[name]) if name in records else "UNTESTED"
        rows[name] = {"cli_on_path": bool(shutil.which(cli)),
                      "instructions_present": (destination(name) / "SKILL.md").is_file(),
                      "operator_observation": status}
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    check = modes.add_parser("baseline")
    check.add_argument("--base", required=True)
    check.add_argument("--repo", type=Path, default=Path.cwd())
    probe = modes.add_parser("discovery")
    probe.add_argument("agent", choices=[*AGENTS, "all"])
    probe.add_argument("--evidence", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.mode == "baseline":
            print(json.dumps(baseline(args.repo, args.base)))
            return 0
        records = {}
        if args.evidence:
            path = args.evidence
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 32768:
                raise ValueError
            records = json.loads(path.read_text(encoding="utf-8"))
        rows = discovery(args.agent, records)
        print(json.dumps({"prompt": PROMPT, "agents": rows}, indent=2))
        statuses = {row["operator_observation"] for row in rows.values()}
        if "FAIL" in statuses:
            return 1
        return 0 if statuses == {"PASS"} and all(
            r["cli_on_path"] and r["instructions_present"] for r in rows.values()) else 2
    except (ValueError, OSError, subprocess.SubprocessError, RecursionError):
        print("BLOCKED: check the clean repository root and full baseline SHA"
              if args.mode == "baseline" else "BLOCKED: invalid discovery evidence")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
