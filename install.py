"""Install the bundled Parallel Mobile Testing skill without replacing existing files."""

import argparse
import os
from pathlib import Path
import shutil
import sys

SOURCE = Path(__file__).resolve().parent / "skills" / "parallel-mobile-testing"
AGENTS = {"codex": "CODEX_HOME", "claude": "CLAUDE_CONFIG_DIR", "gemini": None, "grok": None, "antigravity": None}


def destination(agent):
    if agent == "antigravity":
        return Path.home() / ".gemini" / "config" / "skills" / SOURCE.name
    variable = AGENTS[agent]
    custom = os.environ.get(variable) if variable else None
    root = Path(custom).expanduser() if custom else Path.home() / f".{agent}"
    return root / "skills" / SOURCE.name


def packaged(path):
    return (path.suffix in {".md", ".py", ".json", ".yaml", ".swift"}
            and all(not part.startswith(".") and part != "__pycache__"
                    and Path(part).suffix != ".pyc" for part in path.parts))


def manifest(root):
    files = {}

    def visit(directory):
        for path in directory.iterdir():
            if root == SOURCE and path.name.startswith("."):
                continue
            if path.is_symlink():
                raise ValueError(f"Refusing symbolic link {path}. Move it aside and retry.")
            if path.name in {".DS_Store", "__pycache__"} or path.suffix == ".pyc":
                continue
            if path.is_dir():
                visit(path)
            elif path.is_file():
                if root == SOURCE and not packaged(path.relative_to(root)):
                    continue
                files[path.relative_to(root)] = path.read_bytes()
            else:
                raise ValueError(f"Unsupported file {path}")

    visit(root)
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agents", nargs="+", choices=[*AGENTS, "all"])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="verify installed files without writing")
    mode.add_argument("--upgrade", action="store_true", help="replace recognized versions with recoverable backups")
    mode.add_argument("--restore", metavar="ID", help="recover an upgrade by its backup ID")
    parser.add_argument("--dry-run", action="store_true", help="preview an upgrade or restore without writing")
    parser.add_argument("--keep", action="append", default=[], metavar="AGENT:FILE=SHA256",
                        help="preserve an explicitly reviewed local file on upgrade or check")
    args = parser.parse_args()
    selected = AGENTS if "all" in args.agents else dict.fromkeys(args.agents)
    expected = manifest(SOURCE)
    if Path("SKILL.md") not in expected:
        raise ValueError(f"Missing SKILL.md in {SOURCE}")
    if args.keep and not (args.check or args.upgrade):
        parser.error("--keep requires --upgrade or --check")
    if args.dry_run and not (args.upgrade or args.restore is not None):
        parser.error("--dry-run requires --upgrade or --restore")
    if args.upgrade or args.restore is not None or args.keep:
        from upgrade import run
        return run(args, {a: destination(a) for a in selected}, SOURCE, expected, manifest, packaged)
    missing = set()
    failed = False
    for agent in selected:
        target = destination(agent)
        if target.is_symlink() or (target.exists() and not target.is_dir()):
            raise ValueError(f"Refusing {target}. Move it aside and retry.")
        if not target.exists():
            if args.check:
                print(f"{agent}: missing {target}", file=sys.stderr)
                failed = True
            else:
                missing.add(target)
        elif manifest(target) != expected:
            print(f"{agent}: {target} differs. Review and move it aside before installing.", file=sys.stderr)
            failed = True
        else:
            print(f"{agent}: up to date {target}")
    if failed:
        return 1
    for target in sorted(missing):
        target.mkdir(parents=True)
        for relative, data in expected.items():
            path = target / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(data)
            shutil.copymode(SOURCE / relative, path)
        print(f"Installed {target}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        sys.exit(str(error))
