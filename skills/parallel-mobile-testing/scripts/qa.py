"""Replay a reviewed scenario against a selected local device. Python 3.10+."""

import argparse
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager, ExitStack


def validate(plan, platform=None):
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
        if op == "scroll":
            if query not in ("down", "up"):
                raise ValueError("Scroll down or up")
            continue
        if op == "input":
            if not isinstance(query, dict) or set(query) != {"target", "text"}:
                raise ValueError("Input needs target and text")
            text = query["text"]
            if (
                not isinstance(text, str)
                or not text.strip()
                or len(text) > 128
                or not text.isprintable()
            ):
                raise ValueError("Use 1-128 printable characters of synthetic text")
            if platform == "android" and not re.fullmatch("[a-zA-Z0-9 ]+", text):
                raise ValueError("Android accepts ASCII letters, digits and spaces")
            query = query["target"]
        elif op not in ("tap", "expect"):
            raise ValueError("Unknown operation")
        if not isinstance(query, dict) or len(query) != 1:
            raise ValueError("Provide a single selector")
        field, value = next(iter(query.items()))
        if (
            field not in ("label", "id")
            or not isinstance(value, str)
            or not value.strip()
        ):
            raise ValueError("Select an exact, nonempty label or id")
    if "expect" not in steps[-1]:
        raise ValueError("Finish with a visible expectation")


def capture(driver, folder, index, include_ui_text=False, no_screenshots=False):
    if no_screenshots:
        nodes = driver.visible_nodes()
    else:
        png, nodes = driver.snapshot()
        (folder / f"{index:02}.png").write_bytes(png)
    # Match against the original nodes in memory. Only persist UI strings on opt-in.
    evidence = nodes if include_ui_text else [
        {k: n[k] for k in ("x", "y") if type(n.get(k)) is int}
        for n in nodes
    ]
    (folder / f"{index:02}.json").write_text(
        json.dumps(evidence, indent=2)
    )
    return nodes


def replay(driver, plan, folder, events, wait=6, *, include_ui_text=False, no_screenshots=False):
    if plan is None:
        capture(driver, folder, 0, include_ui_text, no_screenshots)
        return "INSPECTED"
    for index, step in enumerate(plan["steps"], 1):
        op, query = next(iter(step.items()))
        event = {"step": index, **step, "result": "BLOCKED"}
        events.append(event)
        if op == "scroll":
            capture(driver, folder, index, include_ui_text, no_screenshots)
            driver.scroll(query)
            time.sleep(0.8)
            event["result"] = "SCROLLED"
            continue
        if op == "input":
            field, value = next(iter(query["target"].items()))
            event["input"] = {"target": query["target"]}
            capture(driver, folder, index, include_ui_text, no_screenshots)
            driver.enter_text(field, value, query["text"])
            event["result"] = "ENTERED"
            time.sleep(0.6)
            continue
        field, value = next(iter(query.items()))
        deadline = time.monotonic() + wait
        while True:
            nodes = capture(driver, folder, index, include_ui_text, no_screenshots)
            hits = [node for node in nodes if node.get(field) == value]
            if hits or time.monotonic() >= deadline:
                break
            time.sleep(0.4)
        if not hits:
            if not nodes:
                raise RuntimeError(
                    "No readable nodes. Check the driver and foreground app."
                )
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
            raise RuntimeError("Another parallel-mobile-testing run owns this device") from None
        yield


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read_job(raw, base, require_plan=True, allow_usb=False, *, wireless=False, shared=False):
    if not isinstance(raw, dict) or set(raw) - {
        "platform",
        "device",
        "app",
        "plan",
        "port",
        "usb",
    }:
        raise ValueError("Unexpected job fields")
    platform = raw.get("platform")
    device = raw.get("device")
    app = raw.get("app")
    if platform not in ("android", "ios"):
        raise ValueError("Select android or ios")
    usb = raw.get("usb", False)
    if type(usb) is not bool or (usb and (platform != "android" or not allow_usb)):
        raise ValueError("USB devices require explicit --usb authorization on Android")
    if platform == "android":
        device_pattern = r"emulator-[1-9][0-9]*"
        app_pattern = r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+"
    else:
        device_pattern = r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
        app_pattern = r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
    if wireless and (platform != "android" or usb):
        raise ValueError("Select exactly one Android transport")
    if shared:
        from ios import valid_iphone_udid
        if platform != "ios" or not valid_iphone_udid(device):
            raise ValueError("Select the approved physical iPhone")
    elif usb or wireless:
        from android import valid_usb_serial
        if not valid_usb_serial(device):
            raise ValueError("Invalid Android hardware serial")
    elif not isinstance(device, str) or not re.fullmatch(device_pattern, device):
        raise ValueError("Invalid emulator serial or simulator UUID")
    if not isinstance(app, str) or not re.fullmatch(app_pattern, app):
        raise ValueError("Invalid app ID")
    port = raw.get("port", 8100)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid WDA port")
    plan = None
    if require_plan or "plan" in raw:
        if not isinstance(raw.get("plan"), str) or not raw["plan"]:
            raise ValueError("Each job requires a plan file")
        source = base / raw["plan"]
        if not source.is_file():
            raise ValueError("Plan must be a regular file")
        plan = json.loads(source.read_text(encoding="utf-8"))
        validate(plan, platform)
    job = dict(platform=platform, device=device, app=app, port=port, plan=plan, usb=usb)
    if shared or wireless:
        job["transport"] = "shared-wda" if shared else "wireless"
    return job


def read_matrix(path, allow_usb=False):
    runs = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(runs, list) or not runs:
        raise ValueError("Supply a nonempty JSON array of jobs")
    jobs = [read_job(row, path.parent, allow_usb=allow_usb) for row in runs]
    devices = [j["device"].lower() for j in jobs]
    ports = [j["port"] for j in jobs if j["platform"] == "ios"]
    if len(set(devices)) != len(devices) or len(set(ports)) != len(ports):
        raise ValueError("Jobs require distinct devices and distinct WDA ports")
    return jobs


def connect(job):
    if job["platform"] == "ios":
        from ios import IOS

        if job.get("transport") == "shared-wda":
            return IOS(job["device"], job["app"], job["port"], shared=True)
        return IOS(job["device"], job["app"], job["port"])
    from android import Android

    if job.get("transport") == "wireless":
        return Android(job["device"], job["app"], wireless=True)
    if job.get("usb"):
        return Android(job["device"], job["app"], physical=True)
    return Android(job["device"], job["app"])


def run_job(job, folder, root):
    events = []
    plan = job["plan"]
    report = {k: job[k] for k in ("platform", "device", "app")}
    if job.get("check_connection"):
        report.pop("app")
        report["check_connection"] = True
    if job.get("transport"):
        report.update(device="redacted", transport=job["transport"])
    report.update(utc=timestamp(), status="BLOCKED", events=events, usb=job.get("usb", False) or job.get("transport") == "shared-wda")
    try:
        if plan:
            report.update(persona=plan["persona"], goal=plan["goal"])
            (folder / "plan.json").write_text(
                json.dumps(plan, indent=2, ensure_ascii=False)
            )
        with ExitStack() as stack:
            stack.enter_context(exclusive(root, job["device"]))
            if job["platform"] == "ios" and job.get("transport") != "shared-wda":
                stack.enter_context(exclusive(root, f"wda:{job['port']}"))
            driver = connect(job)
            try:
                if job.get("check_connection"):
                    if job["platform"] == "ios":
                        driver.check_connection()
                    report["status"] = "READY"
                    return report
                driver.launch()
                report["actions_started"] = timestamp()
                status = replay(driver, plan, folder, events,
                                include_ui_text=job.get("include_ui_text", False),
                                no_screenshots=job.get("no_screenshots", False))
                report["actions_finished"] = timestamp()
            finally:
                if hasattr(driver, "close"):
                    driver.close()
            report["status"] = status
    except (RuntimeError, OSError, ValueError) as exc:
        report["error"] = str(exc)
    except Exception as exc:
        report["error"] = f"Unexpected driver failure ({type(exc).__name__})"
    finally:
        report["finished"] = timestamp()
        (folder / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2)
        )
    return report


def parallel(jobs, workers, folder, root):
    paths = [folder / f"{i:02}-{job['platform']}" for i, job in enumerate(jobs, 1)]
    for path in paths:
        path.mkdir(mode=0o700)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [pool.submit(run_job, j, path, root) for j, path in zip(jobs, paths)]
        rows = []
        for future, path in zip(pending, paths):
            report = future.result()
            rows.append(
                dict(
                    report=path.name + "/report.json",
                    **{
                        k: v
                        for k, v in report.items()
                        if k not in ("events", "persona", "goal")
                    },
                )
            )
    states = {row["status"] for row in rows}
    status = (
        "BLOCKED" if "BLOCKED" in states else "FAIL" if "FAIL" in states else "PASS"
    )
    result = dict(status=status, runs=rows)
    (folder / "report.json").write_text(json.dumps(result, indent=2))
    return result


def run_shared(device):
    from ios import shared_runner

    runner = shared_runner(device)
    # The broker holds a single exclusive lease for the entire child process.
    command = [str(runner), "run", sys.executable, "-B", str(Path(__file__).resolve()), *sys.argv[1:]]
    env = dict(os.environ, PMT_SHARED_CHILD="1")
    env.pop("WDA_URL", None)
    result = subprocess.run(command, env=env, stderr=subprocess.PIPE)
    if result.stderr or result.returncode not in (0, 1, 2):
        if b"Another project is using WDA" in result.stderr:
            raise RuntimeError("Shared WDA is busy. Wait for the current owner.")
        raise RuntimeError("Shared WDA unavailable. Check USB, unlock state and runner status.")
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="platform", required=True)
    for platform in ("android", "ios"):
        sub = commands.add_parser(platform)
        sub.add_argument("--device", required=True)
        sub.add_argument("--app")
        sub.add_argument("--check-connection", action="store_true",
                         help="Verify wireless Android or shared WDA without launching an app")
        sub.add_argument("--port", type=int, default=8100, help="Local WDA port")
        sub.add_argument("--plan", help="Reviewed JSON. Omit for inspection.")
    commands.choices["ios"].add_argument("--shared-wda", action="store_true",
                                        help="Use the approved USB iPhone via wda-shared run")
    commands.choices["android"].add_argument("--wireless", action="store_true",
                                            help="Reconnect the approved Android hardware serial")
    multi = commands.add_parser("parallel", help="Run independent reviewed plans")
    multi.add_argument("--matrix", type=Path, required=True)
    multi.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    for command in (commands.choices["ios"], commands.choices["android"], multi):
        command.add_argument("--no-screenshots", action="store_true",
                             help="Skip PNG evidence on every device. Keep selector matching.")
        command.add_argument("--include-ui-text", action="store_true",
                             help="Save untrusted UI strings in local JSON for selector discovery.")
    for command in (commands.choices["android"], multi):
        command.add_argument("--usb", action="store_true", help="Authorize explicitly selected USB Android test devices")
    args = parser.parse_args()
    os.umask(0o077)
    root = (Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing").resolve()
    if any(
        p in root.parts
        for p in ("Documents", "Desktop", "Mobile Documents", "CloudStorage")
    ):
        parser.error("Choose a local, non-synced Developer directory")
    try:
        if args.platform == "parallel":
            jobs = read_matrix(args.matrix, allow_usb=args.usb)
        else:
            shared = getattr(args, "shared_wda", False)
            wireless = getattr(args, "wireless", False)
            if args.check_connection:
                if not (shared or wireless) or args.plan or args.app:
                    parser.error("--check-connection requires --shared-wda or --wireless without --plan or --app")
            elif not args.app:
                parser.error("--app is required for replay or inspection")
            raw = dict(platform=args.platform, device=args.device, port=args.port,
                       app=args.app or "local.preflight", usb=getattr(args, "usb", False))
            if args.plan is not None:
                raw["plan"] = args.plan
            job = read_job(raw, Path.cwd(), False, allow_usb=raw["usb"],
                           shared=shared, wireless=wireless)
            job["check_connection"] = args.check_connection
            if shared and os.environ.get("PMT_SHARED_CHILD") != "1":
                return run_shared(job["device"])
        for target in jobs if args.platform == "parallel" else [job]:
            target["include_ui_text"] = args.include_ui_text
            target["no_screenshots"] = args.no_screenshots
    except RuntimeError as exc:
        print("BLOCKED", exc)
        return 2
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=root))
    if args.platform == "parallel":
        report = parallel(jobs, args.jobs, folder, root)
        for row in report["runs"]:
            print(row["platform"], row["status"], row["report"], row.get("error", ""))
    else:
        report = run_job(job, folder, root)
    print(report["status"], folder, report.get("error", ""))
    return {"FAIL": 1, "BLOCKED": 2}.get(report["status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
