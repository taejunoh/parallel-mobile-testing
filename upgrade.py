"""Explicit upgrade and rollback for install.py. No network or agent processes."""
from contextlib import ExitStack
import ctypes
import fcntl
from itertools import combinations
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import uuid


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(root):
    """Directory exchange moves everything, including files ignored by installation."""
    entries = {}

    def visit(path):
        mode = path.lstat().st_mode
        key = str(path.relative_to(root))
        if stat.S_ISDIR(mode):
            entries[key] = [mode]
            for child in path.iterdir():
                visit(child)
        elif stat.S_ISREG(mode):
            entries[key] = [mode, digest(path.read_bytes())]
        else:
            raise ValueError(f"Unsupported recovery entry {path}")

    visit(root)
    return digest(json.dumps(entries, sort_keys=True).encode())


def versions(source, expected, packaged):
    """Use complete tracked trees from the local checkout, never a per-file mix."""
    root = source.parents[1]
    require((root / ".git").exists(), "Upgrade from a trusted Git checkout with the previous revision")
    prefix = source.relative_to(root).as_posix() + "/"

    def git(*args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1")
        result = subprocess.run(["git", *args], cwd=root, env=env, capture_output=True)
        require(result.returncode == 0, "Cannot inspect local installation history")
        return result.stdout

    def at(rev):
        tree = {}
        for entry in git("ls-tree", "-rz", rev, "--", prefix).split(b"\0")[:-1]:
            metadata, name = entry.split(b"\t", 1)
            mode, kind, oid = metadata.split()
            path = Path(os.fsdecode(name).removeprefix(prefix))
            if packaged(path):
                require(mode in (b"100644", b"100755") and kind == b"blob", "Unsupported bundled Git entry")
                tree[path] = oid.decode()
        return tree

    head = git("rev-parse", "--verify", "HEAD").decode().strip()
    tree = at(head)
    require(expected.keys() == tree.keys() and all(blob(expected[k], oid) == oid for k, oid in tree.items()),
            "Bundled files differ from HEAD. Review the checkout before upgrading.")
    for rev in git("log", "--format=%H", head, "--", prefix).decode().splitlines():
        tree = at(rev)
        if Path("SKILL.md") in tree:
            yield rev, tree


def blob(data, oid):
    header = f"blob {len(data)}\0".encode()
    return hashlib.new("sha256" if len(oid) == 64 else "sha1", header + data, usedforsecurity=False).hexdigest()


def identify(history, current, expected, keep):
    for rev, tree in history:
        if current.keys() != tree.keys():
            continue
        # Preserve an override only when upstream did not change the same file.
        if all(blob(expected[k] if k in keep else current[k], oid) == oid for k, oid in tree.items()):
            return rev
    raise ValueError("Unknown installation or conflicting upstream and local edits. Review the diff first.")


def validate(files):
    require(bool(files.get(Path("SKILL.md"))), "Missing skill instructions")
    for path, data in files.items():
        if path.suffix == ".py":
            try:
                compile(data, str(path), "exec")
            except SyntaxError:
                raise ValueError(f"Invalid Python in {path}") from None
        elif path.suffix == ".json":
            json.loads(data)


def exchange(a, b):
    """Swap two complete directories on one volume. No delete or copy fallback."""
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin":
        rc = libc.renamex_np(os.fsencode(a), os.fsencode(b), 2)
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        rc = libc.renameat2(-100, os.fsencode(a), -100, os.fsencode(b), 2)
    else:
        raise ValueError("Atomic directory exchange requires macOS or Linux with renameat2")
    if rc:
        raise OSError(ctypes.get_errno(), "Cannot atomically exchange installation and backup")


def safe(path):
    require(path.is_absolute() and ".." not in path.parts, "Expected an absolute installation root")
    for p in (path, *path.parents):
        # macOS temporary homes often start with one of these system aliases.
        if sys.platform == "darwin" and p in (Path("/var"), Path("/tmp")) and p.resolve() == Path("/private") / p.name:
            continue
        require(not p.is_symlink(), f"Refusing symbolic link {p}")


def run(args, targets, source, expected, manifest, packaged):
    restoring = args.restore is not None
    token = args.restore if restoring else uuid.uuid4().hex
    require(re.fullmatch("[0-9a-f]{32}", token), "Invalid backup ID")
    roots = []
    for path in targets.values():
        safe(path)
        require(path.is_dir(), f"Missing installation {path}. Install it first.")
        backup_root = path.parent.parent / ".parallel-mobile-testing-backups"
        safe(backup_root)
        roots.extend([path.resolve(), backup_root.resolve()])
    for left, right in combinations(roots, 2):
        # samefile catches aliases on case-insensitive filesystems as well.
        for a, b in ((left, right), (right, left)):
            require(not b.is_relative_to(a) and not (a.exists() and any(
                p.exists() and a.samefile(p) for p in (b, *b.parents))),
                "Overlapping installation or backup directories")
    with ExitStack() as locks:
        for parent in sorted({p.parent.resolve() for p in targets.values()}):
            fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            locks.callback(os.close, fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Another installer owns the skills directory") from None
        history = list(versions(source, expected, packaged)) if args.upgrade else []
        return apply(args, targets, source, expected, manifest, token, restoring, history)


def apply(args, targets, source, expected, manifest, token, restoring, history):
    overrides = {a: {} for a in targets}
    for spec in args.keep:
        agent, _, item = spec.partition(":")
        raw, _, checksum = item.rpartition("=")
        path = Path(raw)
        require(agent in targets and path in expected and str(path) == raw
                and path not in overrides[agent] and re.fullmatch("[0-9a-f]{64}", checksum),
                "Expected a unique selected AGENT:FILE=SHA256 from the bundled skill")
        overrides[agent][path] = checksum

    changes = []
    receipts = {}
    for agent, path in targets.items():
        safe(path)
        folder = path.parent.parent / ".parallel-mobile-testing-backups" / token
        receipt, backup = folder / "receipt.json", folder / "tree"
        safe(backup)
        safe(receipt)
        before = fingerprint(path)
        if restoring:
            require(receipt.is_file() and backup.is_dir(), f"{agent}: missing recovery record")
            record = json.loads(receipt.read_bytes())
            require(isinstance(record, dict) and record.get("agent") == agent
                    and set(record) == {"agent", "old", "new"}, "Invalid recovery record")
            wanted = None
            pair = (before, fingerprint(backup))
            receipts[agent] = pair
            if pair == (record["old"], record["new"]):
                print(f"{agent}: already restored")
                continue
            require(pair == (record["new"], record["old"]), f"{agent}: installation or backup edited")
            print(f"{agent}: restore {token}")
        else:
            current = manifest(path)
            receipts[agent] = (before, None)
            wanted = expected.copy()
            for key, checksum in overrides[agent].items():
                require(key in current and digest(current[key]) == checksum, f"{agent}: override mismatch {key}")
                wanted[key] = current[key]
                print(f"{agent}: preserve {key}")
            validate(wanted)
            if current == wanted:
                print(f"{agent}: up to date")
                continue
            require(not args.check, f"{agent}: installed files differ")
            rev = identify(history, current, expected, overrides[agent])
            print(f"{agent}: upgrade from {rev} to bundled files")
            for key in sorted(current.keys() | wanted.keys()):
                if current.get(key) != wanted.get(key):
                    action = "add" if key not in current else "remove" if key not in wanted else "update"
                    print(f"  {action} {key}")
        changes.append((agent, path, backup, wanted))

    if args.dry_run or not changes:
        return 0
    if not restoring:
        for agent, path, backup, wanted in changes:
            backup.mkdir(mode=0o700, parents=True, exist_ok=False)
            for key, data in wanted.items():
                dest = backup / key
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as f:
                    f.write(data)
                dest.chmod(((path if key in overrides[agent] else source) / key).stat().st_mode & 0o777)
            require(manifest(backup) == wanted, "Staged installation differs")
            receipts[agent] = (receipts[agent][0], fingerprint(backup))
            record = dict(agent=agent, old=receipts[agent][0], new=receipts[agent][1])
            with (backup.parent / "receipt.json").open("x") as f:
                json.dump(record, f)
        print(f"Recovery: python3 -B install.py --restore {token}", *(c[0] for c in changes), flush=True)

    moved = []
    try:
        for agent, path, backup, _ in changes:
            safe(path)
            safe(backup)
            current, wanted = receipts[agent]
            require(fingerprint(path) == current and fingerprint(backup) == wanted,
                    f"{agent}: installation changed before exchange")
            exchange(path, backup)
            moved.append((path, backup, current, wanted))
            require(fingerprint(path) == wanted and fingerprint(backup) == current,
                    f"{agent}: verification failed after exchange")
            print(f"{agent}: verified")
    except BaseException:
        for path, backup, current, wanted in reversed(moved):
            if fingerprint(path) == wanted and fingerprint(backup) == current:
                exchange(path, backup)
        raise
    return 0
