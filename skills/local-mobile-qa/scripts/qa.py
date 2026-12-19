"""Replay a reviewed scenario against one local simulator. Python 3.10+."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time
from contextlib import contextmanager


def validate(plan):
    if not isinstance(plan, dict) or set(plan) != {"persona", "goal", "steps"}:
        raise ValueError("Expected persona, goal and steps")
    for key in ("persona", "goal"):
        if not isinstance(plan[key], str) or not plan[key].strip():
            raise ValueError("Persona and goal must be nonempty text")
    steps = plan["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 50:
        raise ValueError("Provide 1 to 50 steps per scenario")
    for step in steps:
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError("Provide one operation per step")
        op, query = next(iter(step.items()))
        if op not in ("tap", "expect") or not isinstance(query, dict) or len(query) != 1:
            raise ValueError("Use tap or expect with one selector")
        field, value = next(iter(query.items()))
        if field not in ("label", "id") or not isinstance(value, str) or not value.strip():
            raise ValueError("Select an exact, nonempty label or id")
    if "expect" not in steps[-1]:
        raise ValueError("Finish with a visible expectation")


def capture(driver, folder, index):
    png, nodes = driver.snapshot()
    (folder / f"{index:02}.png").write_bytes(png)
    (folder / f"{index:02}.json").write_text(json.dumps(nodes, ensure_ascii=False, indent=2))
    return nodes


def replay(driver, plan, folder, events, wait=6):
    if plan is None:
        capture(driver, folder, 0)
        return "INSPECTED"
    for index, step in enumerate(plan["steps"], 1):
        op, query = next(iter(step.items()))
        field, value = next(iter(query.items()))
        deadline = time.monotonic() + wait
        events.append({"step": index, **step, "result": "BLOCKED"})
        while True:
            nodes = capture(driver, folder, index)
            hits = [node for node in nodes if node.get(field) == value]
            if hits or time.monotonic() >= deadline:
                break
            time.sleep(0.4)
        if not hits:
            if not nodes:
                raise RuntimeError("No readable nodes. Check the driver and foreground app.")
            if op == "expect":
                events[-1]["result"] = "FAIL"
                return "FAIL"
            raise RuntimeError("Tap target missing. Inspect the last capture.")
        if op == "tap":
            points = {(h["x"], h["y"]) for h in hits}
            if len(points) != 1:
                raise RuntimeError("Ambiguous target. Use a unique selector.")
            driver.tap(*points.pop())
            time.sleep(0.6)
        events[-1]["result"] = "MATCHED" if op == "expect" else "TAPPED"
    return "PASS"


@contextmanager
def exclusive(root, device):
    import hashlib
    lock = root / (hashlib.sha256(device.lower().encode()).hexdigest() + ".lock")
    with lock.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another local-mobile-qa run owns this device") from None
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=["android", "ios"])
    parser.add_argument("--device", required=True, help="Simulator UDID or emulator-N")
    parser.add_argument("--app", required=True, help="Bundle ID or package")
    parser.add_argument("--port", type=int, default=8100, help="Local WDA port")
    parser.add_argument("--plan", type=Path, help="Reviewed JSON. Omit for inspection only.")
    args = parser.parse_args()
    os.umask(0o077)
    root = (Path.home() / "Developer/LocalArtifacts/local-mobile-qa").resolve()
    if any(p in root.parts for p in ("Documents", "Desktop", "Mobile Documents", "CloudStorage")):
        parser.error("Choose a local, non-synced Developer directory")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root))
    events = []
    report = dict(platform=args.platform, device=args.device, app=args.app,
                  utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  status="BLOCKED", events=events)
    try:
        plan = None
        if args.plan:
            plan = json.loads(args.plan.read_text())
            validate(plan)
            report.update(persona=plan["persona"], goal=plan["goal"])
            (folder / "plan.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False))
        with exclusive(root, args.device):
            if args.platform == "ios":
                from ios import IOS
                driver = IOS(args.device, args.app, args.port)
            else:
                from android import Android
                driver = Android(args.device, args.app)
            try:
                driver.launch()
                status = replay(driver, plan, folder, events)
            finally:
                if hasattr(driver, "close"):
                    driver.close()
            report["status"] = status
    except (ValueError, RuntimeError, OSError, TimeoutError) as exc:
        report["error"] = str(exc)
    finally:
        (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(report["status"], folder, report.get("error", ""))
    return {"FAIL": 1, "BLOCKED": 2}.get(report["status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
