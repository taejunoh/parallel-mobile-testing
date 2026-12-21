"""Exercise a reviewed local queue with a virtual clock. No device required."""

import argparse
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import time
import uuid

FIXTURE = Path(__file__).resolve().with_name("sample_queue.py")


class Mismatch(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise Mismatch(reason)


class Adapter:
    """One disposable working directory per case, shared across restarts."""

    def __init__(self, path, directory):
        self.path = path
        self.directory = directory
        self.process = None
        self.deadline = time.monotonic() + 30

    def stop(self):
        proc, self.process = self.process, None
        if proc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()

    def call(self, op, now, **data):
        if self.process is None:
            self.process = subprocess.Popen(
                [sys.executable, "-I", "-B", str(self.path)],
                cwd=self.directory,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                start_new_session=True,
                env=dict(
                    HOME=self.directory,
                    TMPDIR=self.directory,
                    PATH=os.defpath,
                    DISABLE_TELEMETRY="1",
                    DO_NOT_TRACK="1",
                ),
            )
        proc = self.process
        request = json.dumps(dict(op=op, now=now, **data)).encode() + b"\n"
        if proc.stdin.write(request) != len(request):
            raise OSError
        line = bytearray()
        end = min(time.monotonic() + 5, self.deadline)
        while not line.endswith(b"\n"):
            remaining = end - time.monotonic()
            if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
                raise TimeoutError
            block = os.read(proc.stdout.fileno(), 8192)
            if not block or len(line) + len(block) > 65536:
                raise ValueError
            line.extend(block)
        result = json.loads(line)
        if not isinstance(result, dict):
            raise ValueError
        if op in ("ack", "enqueue") and result:
            raise ValueError
        return result


def exercise(adapter, case):
    delay, restart = case["outage_seconds"], case["restart"]
    item = {"id": uuid.uuid4().hex, "value": 6}
    now = 0

    def call(op, **kwargs):
        case["stage"] = op
        return adapter.call(op, now, **kwargs)

    def inspect(pending, saved):
        state = call("inspect")
        for key, expected in (("pending", pending), ("saved", saved)):
            rows = state[key]
            require(
                rows == ([item] if expected else []),
                key + " count, ID or value mismatch",
            )
            if expected:
                require(type(rows[0]["value"]) is int, "incorrect value type")

    def poll():
        result = call("poll")["item"]
        if result is None:
            return False
        require(result == item and type(result["value"]) is int, "wrong retry payload")
        return True

    def retry(start):
        nonlocal now
        for now in range(start, start + 61):
            if poll():
                return
        raise Mismatch("no retry within 60 virtual seconds")

    def deliver():
        ack = call("deliver", **item)["ack"]
        require(ack == item["id"], "wrong receipt ID")
        inspect(True, True)
        return ack

    inspect(False, False)
    call("enqueue", **item)
    require(poll(), "missing initial send")
    case["dropped"] = 1
    inspect(True, False)
    for now in sorted({delay // 2, delay - 1}):
        if restart and now == delay // 2:
            adapter.stop()
            inspect(True, False)
        if poll():
            case["dropped"] += 1
        inspect(True, False)

    # Advance virtual time to the next retry after connectivity returns.
    retry(delay)
    case["retry_at"] = now
    now += 2  # Delayed delivery. Lose the first receipt after the receiver commits.
    deliver()
    if restart:
        adapter.stop()
        inspect(True, True)
    call("ack", id="unrelated")
    inspect(True, True)
    retry(now + 1)
    ack = deliver()
    call("ack", id=ack)
    if restart:
        adapter.stop()
    now += 60
    inspect(False, True)
    require(call("poll")["item"] is None, "resent after acknowledgement")
    inspect(False, True)
    case.update(
        status="PASS", stage="complete", saved=1, pending=0, elapsed_virtual=now
    )


def run(path, directory, delay, restart):
    case = dict(outage_seconds=delay, restart=restart, status="BLOCKED", stage="setup")
    try:
        with tempfile.TemporaryDirectory(dir=directory) as work:
            adapter = Adapter(path, work)
            try:
                exercise(adapter, case)
            finally:
                adapter.stop()
    except Mismatch as exc:
        case.update(status="FAIL", reason=str(exc))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        subprocess.SubprocessError,
    ) as exc:
        case["reason"] = type(exc).__name__
    return case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out", type=Path, required=True, help="New private local directory"
    )
    parser.add_argument(
        "--adapter",
        type=Path,
        help="Reviewed local Python adapter with synthetic data only",
    )
    parser.add_argument("--seconds", type=int, nargs="+", default=[15, 60, 600, 1800])
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    path = (args.adapter or FIXTURE).resolve()
    out = args.out.resolve()
    if not path.is_file() or path.suffix != ".py":
        parser.error("Expected a local Python file")
    if (
        not 1 <= args.repeat <= 50
        or len(args.seconds) * args.repeat > 100
        or any(not 5 <= s <= 86400 for s in args.seconds)
    ):
        parser.error(
            "Use 5–86400 seconds, 1–50 repetitions and at most 100 combinations"
        )
    if set(out.parts) & {"Documents", "Desktop", "Mobile Documents", "CloudStorage"}:
        parser.error("Use a non-synced local directory")
    os.umask(0o077)
    try:
        out.mkdir(mode=0o700)
    except OSError:
        parser.error("Choose a new directory in an existing writable parent")
    source = "fixture" if path == FIXTURE else "adapter"
    cases = []
    report = dict(kind="virtual", source=source, status="BLOCKED", cases=cases)
    target = out / "report.json"
    target.write_text(json.dumps(report))
    for iteration in range(1, args.repeat + 1):
        for seconds in args.seconds:
            for restart in (False, True):
                case = run(path, out, seconds, restart)
                case["iteration"] = iteration
                cases.append(case)
                print(
                    source,
                    seconds,
                    "restart" if restart else "continuous",
                    case["status"],
                    flush=True,
                )
                target.write_text(json.dumps(report, indent=2))
                if case["status"] == "BLOCKED":
                    return 2
    failed = any(c["status"] == "FAIL" for c in cases)
    report["status"] = "FAIL" if failed else "PASS"
    target.write_text(json.dumps(report, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
