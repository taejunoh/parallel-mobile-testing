"""Replay a reviewed scenario against a selected local device. Python 3.10+."""

import argparse
import hashlib
import re
import uuid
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

from assertions_ui import capture, replay, validate


def acquire(handle, seconds, message):
    """Wait only on explicit lock contention, never retry a device command."""
    deadline = time.monotonic() + seconds if seconds else None
    delay = 0.25
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining = deadline - time.monotonic() if deadline else 0
            if remaining <= 0:
                raise RuntimeError(message) from None
            time.sleep(min(remaining, delay))
            if time.monotonic() >= deadline:
                raise RuntimeError(message) from None
            delay = min(2, delay * 2)


@contextmanager
def exclusive(root, device, seconds=0):
    lock = root / (hashlib.sha256(device.lower().encode()).hexdigest() + ".lock")
    with lock.open("a") as handle:
        acquire(handle, seconds, "Another parallel-mobile-testing run owns this device")
        yield


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def read_job(raw, base, require_plan=True, allow_usb=False, *, wireless=False, shared=False, manage_virtual=False):
    if not isinstance(raw, dict) or set(raw) - {
        "platform",
        "device",
        "app",
        "plan",
        "port",
        "usb", "avd", "build", "os_version",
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
    for field in ("build", "os_version"):
        if field in raw:
            label = raw[field]
            if not isinstance(label, str) or not label.isprintable() or not label.strip() or len(label) > 128:
                raise ValueError("Expected a short printable build or OS version")
            job[field] = label.strip()
    if "avd" in raw and not (manage_virtual and platform == "android"):
        raise ValueError("AVD selection requires managed virtual Android")
    if manage_virtual:
        if usb or wireless or shared:
            raise ValueError("Virtual lifecycle cannot manage hardware")
        if platform == "android":
            avd = raw.get("avd")
            if not isinstance(avd, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", avd):
                raise ValueError("Supply an existing Android AVD name")
            number = device.removeprefix("emulator-")
            if len(number) != 4 or not 5554 <= int(number) <= 5682 or int(number) % 2:
                raise ValueError("Select an even Android emulator port from 5554 to 5682")
            job["avd"] = avd
        job["manage_virtual"] = True
    if shared or wireless:
        job["transport"] = "shared-wda" if shared else "wireless"
    return job


def read_matrix(path, allow_usb=False, *, manage_virtual=False, serialize=False):
    runs = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(runs, list) or not runs:
        raise ValueError("Supply a nonempty JSON array of jobs")
    jobs = [read_job(row, path.parent, allow_usb=allow_usb, manage_virtual=manage_virtual) for row in runs]
    devices = [j["device"].lower() for j in jobs]
    ports = [j["port"] for j in jobs if j["platform"] == "ios"]
    avds = [j["avd"].lower() for j in jobs if "avd" in j]
    if not serialize and any(len(set(keys)) != len(keys) for keys in (devices, ports, avds)):
        raise ValueError("Jobs require distinct devices and distinct WDA ports and AVDs")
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


def digest(data):
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def redact(value, secrets):
    if isinstance(value, dict):
        return {k: redact(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str) and secrets:
        return re.sub("|".join(map(re.escape, secrets)), "[redacted]", value)
    return value


def explain(exc):
    if isinstance(exc, (RuntimeError, OSError, ValueError)):
        return str(exc) or type(exc).__name__
    return f"Unexpected driver failure ({type(exc).__name__})"


def cleanup_error(report, exc):
    report["cleanup_status"] = "BLOCKED"
    report.setdefault("cleanup_errors", []).append(explain(exc))


def execute(job, report, folder, private):
    driver = connect(job)
    try:
        if job.get("check_connection"):
            if job["platform"] == "ios":
                driver.check_connection()
            report["test_status"] = "READY"
            return
        driver.launch()
        report["actions_started"] = timestamp()
        try:
            if job.get("explore"):
                from explore import explore
                report["test_status"] = explore(driver, job, report, folder, private)
                return
            report["test_status"] = replay(
                driver, job["plan"], folder, report["events"],
                include_ui_text=job.get("include_ui_text", False),
                no_screenshots=job.get("no_screenshots", False))
        finally:
            report["actions_finished"] = timestamp()
    finally:
        if hasattr(driver, "close"):
            try:
                driver.close()
                report["cleanup_status"] = "PASS"
            except Exception as exc:
                cleanup_error(report, exc)
        # Launch and UI capture may have attempted their own cleanup.
        if isinstance(getattr(driver, "cleanup_error", None), Exception):
            cleanup_error(report, driver.cleanup_error)


def run_job(job, folder, root):
    plan = job["plan"]
    device = job["device"]
    platform = job["platform"]
    physical = bool(job.get("usb") or job.get("transport"))
    report = dict(run_id=uuid.uuid4().hex, platform=platform, utc=timestamp(),
                  device="redacted" if physical or platform == "ios" else device,
                  device_key=digest([platform, device.lower() if platform == "ios" else device, job.get("avd")]),
                  usb=job.get("usb", False) or job.get("transport") == "shared-wda",
                  test_status="BLOCKED", cleanup_status="NOT_NEEDED", events=[])
    for key in ("transport", "build", "os_version"):
        if key in job:
            report[key] = job[key]
    if job.get("check_connection"):
        report["check_connection"] = True
    else:
        report["app"] = job["app"]
    secrets = [device] if physical or platform == "ios" else []
    if plan:
        report["capture_mode"] = {"screenshots": not job.get("no_screenshots", False),
                                  "ui_text": job.get("include_ui_text", False)}
        secrets.extend(step["input"]["text"] for step in plan["steps"] if "input" in step)
        secrets.sort(key=len, reverse=True)
        report.update(persona=plan["persona"], goal=plan["goal"], plan_digest=digest(plan))
    try:
        if job.get("blocked_by_cleanup"):
            raise RuntimeError("A previous job could not confirm cleanup of this resource")
        if plan:
            saved = plan if job.get("include_plan_text") else redact(plan, secrets)
            if not job.get("include_plan_text"):
                for step in saved["steps"]:
                    if "input" in step:
                        step["input"]["text"] = None  # Never replay a placeholder as real text.
            (folder / "plan.json").write_text(json.dumps(saved, indent=2, ensure_ascii=False))
        with ExitStack() as stack:
            stack.enter_context(exclusive(root, device, job.get("wait_ready", 0)))
            if platform == "ios" and job.get("transport") != "shared-wda":
                stack.enter_context(exclusive(root, f"wda:{job['port']}"))
            if job.get("manage_virtual"):
                from lifecycle import managed
                if job.get("avd"):
                    stack.enter_context(exclusive(root, "avd:" + job["avd"]))
                stack.enter_context(managed(job, report))
            try:
                execute(job, report, folder, secrets)
            except Exception as exc:
                report["error"] = explain(exc)
    except Exception as exc:
        if "error" in report or report["test_status"] != "BLOCKED":
            cleanup_error(report, exc)
        else:
            report["error"] = explain(exc)
    finally:
        report["finished"] = timestamp()
        report["status"] = ("BLOCKED" if report["cleanup_status"] == "BLOCKED"
                            else report["test_status"])
        for key in ("error", "cleanup_errors", "persona", "goal"):
            if key in report:
                report[key] = redact(report[key], secrets)
        for event in report["events"]:
            for key in event.keys() - {"result", "step"}:
                event[key] = redact(event[key], secrets)
        (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def parallel(jobs, workers, folder, root):
    paths = [folder / f"{i:02}-{job['platform']}" for i, job in enumerate(jobs, 1)]
    for path in paths:
        path.mkdir(mode=0o700)
    # A serialized retry cannot assume a resource was released after a cleanup failure.
    blocked = set()

    def submit_job(job, path):
        if workers != 1:
            return run_job(job, path, root)
        resources = {("device", job["device"].lower())}
        if job["platform"] == "ios":
            resources.add(("port", job["port"]))
        if job.get("avd"):
            resources.add(("avd", job["avd"].lower()))
        result = run_job(dict(job, blocked_by_cleanup=bool(resources & blocked)), path, root)
        if result["cleanup_status"] == "BLOCKED":
            blocked.update(resources)
        return result

    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = [pool.submit(submit_job, j, path) for j, path in zip(jobs, paths)]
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


def run_shared(device, seconds=0):
    from ios import shared_runner

    runner = shared_runner(device)
    if seconds:
        # Probe the broker lease without running any child. Release before the
        # broker acquires it. Losing the race is BLOCKED, never a second run.
        try:
            with runner.with_name("exclusive").open("rb") as handle:
                acquire(handle, seconds, "Timed out waiting for shared WDA")
        except FileNotFoundError:
            pass  # A first-time broker creates the lease itself.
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
    import preview_replay
    preview_replay.add_options(commands.add_parser("preview", help="Test a local SwiftUI Cloud Preview"))
    for platform in ("android", "ios"):
        sub = commands.add_parser(platform)
        sub.add_argument("--device", required=True)
        sub.add_argument("--build", help="Verified installed build label for comparison")
        sub.add_argument("--os-version", help="Verified device OS version for comparison")
        sub.add_argument("--app")
        sub.add_argument("--check-connection", action="store_true",
                         help="Verify wireless Android or shared WDA without launching an app")
        sub.add_argument("--wait-ready", type=int, default=0, metavar="SECONDS",
                         help="Wait up to 300 seconds for a physical device lease")
        sub.add_argument("--port", type=int, default=8100, help="Local WDA port")
        sub.add_argument("--explore", action="store_true", help="Interactive JSON lines on one device")
        sub.add_argument("--plan", help="Reviewed JSON. Omit for inspection.")
    commands.choices["ios"].add_argument("--shared-wda", action="store_true",
                                        help="Use the approved USB iPhone via wda-shared run")
    commands.choices["android"].add_argument("--wireless", action="store_true",
                                            help="Reconnect the approved Android hardware serial")
    commands.choices["android"].add_argument("--avd", help="Existing AVD name for --manage-virtual")
    multi = commands.add_parser("parallel", help="Run independent reviewed plans")
    multi.add_argument("--serialize-conflicts", action="store_true",
                       help="Permit repeated targets and run the matrix in order")
    multi.add_argument("--matrix", type=Path, required=True)
    multi.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    for command in (commands.choices["ios"], commands.choices["android"], multi):
        command.add_argument("--manage-virtual", action="store_true",
                             help="Manage dedicated existing virtual devices only")
        command.add_argument("--include-plan-text", action="store_true",
                             help="Keep synthetic input in the private plan copy")
        images = command.add_mutually_exclusive_group()
        images.add_argument("--screenshots", action="store_true",
                            help="Allow PNG evidence even for plans with synthetic input")
        images.add_argument("--no-screenshots", action="store_true",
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
    if args.platform == "preview":
        return preview_replay.run(args, root)
    try:
        if args.platform == "parallel":
            jobs = read_matrix(args.matrix, allow_usb=args.usb, manage_virtual=args.manage_virtual,
                               serialize=args.serialize_conflicts)
            if args.serialize_conflicts:
                args.jobs = 1
        else:
            shared = getattr(args, "shared_wda", False)
            wireless = getattr(args, "wireless", False)
            if args.explore and (args.plan is not None or args.check_connection or args.screenshots):
                parser.error("--explore cannot be combined with a plan, connection check or screenshots")
            if args.check_connection:
                if not (shared or wireless) or args.plan or args.app:
                    parser.error("--check-connection requires --shared-wda or --wireless without --plan or --app")
            elif not args.app:
                parser.error("--app is required for replay or inspection")
            raw = dict(platform=args.platform, device=args.device, port=args.port,
                       app=args.app or "local.preflight", usb=getattr(args, "usb", False))
            for field in ("avd", "build", "os_version"):
                if getattr(args, field, None) is not None:
                    raw[field] = getattr(args, field)
            if args.plan is not None:
                raw["plan"] = args.plan
            job = read_job(raw, Path.cwd(), False, allow_usb=raw["usb"],
                           shared=shared, wireless=wireless, manage_virtual=args.manage_virtual)
            job["check_connection"] = args.check_connection
            job["explore"] = args.explore
            if not 0 <= args.wait_ready <= 300 or (args.wait_ready and not (shared or wireless or raw["usb"])):
                parser.error("--wait-ready requires hardware and 0–300 whole seconds")
            if shared and os.environ.get("PMT_SHARED_CHILD") != "1":
                return run_shared(job["device"], args.wait_ready)
            if not shared:
                job["wait_ready"] = args.wait_ready
        for target in jobs if args.platform == "parallel" else [job]:
            target["include_plan_text"] = args.include_plan_text
            target["include_ui_text"] = args.include_ui_text
            has_input = any("input" in step for step in (target["plan"] or {}).get("steps", []))
            target["no_screenshots"] = args.no_screenshots or (has_input and not args.screenshots)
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
    for row in report.get("runs", [report]):
        if row.get("cleanup_status") == "BLOCKED":
            print("Test", row["test_status"], "cleanup BLOCKED", *row.get("cleanup_errors", []))
    return {"FAIL": 1, "BLOCKED": 2}.get(report["status"], 0)


if __name__ == "__main__":
    raise SystemExit(main())
