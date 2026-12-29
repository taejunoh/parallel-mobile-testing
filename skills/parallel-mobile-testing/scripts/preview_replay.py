"""Replay reviewed actions in a running SwiftUI Cloud Preview on this computer."""

import hashlib
import json
import re
from pathlib import Path
import tempfile

MODES = ("Full window", "Phone", "Tablet", "Foldable")


def validate_plan(data):
    if not isinstance(data, dict) or set(data) != {"steps"}:
        raise ValueError
    steps = data["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 100:
        raise ValueError
    for step in steps:
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError
        action, label = next(iter(step.items()))
        if action == "count":
            if not isinstance(label, dict) or set(label) != {"text", "equals"}:
                raise ValueError
            if type(label["equals"]) is not int or not 0 <= label["equals"] <= 1000:
                raise ValueError
            label = label["text"]
        elif action not in ("tap", "expect"):
            raise ValueError
        if not isinstance(label, str) or not label.strip() or len(label) > 160:
            raise ValueError
    if "tap" in steps[-1]:
        raise ValueError
    return steps


def add_options(parser):
    parser.add_argument("--port", type=int, required=True, help="Local SwiftUI viewer port")
    parser.add_argument("--plan", type=Path, required=True, help="Reviewed preview JSON")
    parser.add_argument("--mode", choices=MODES, default="Full window")
    parser.add_argument("--timeout", type=int, default=15, help="Seconds per operation (1–60)")
    parser.add_argument("--channel", choices=["chrome", "chromium"], default="chromium")
    recording = parser.add_mutually_exclusive_group()
    recording.add_argument("--record", action="store_true", help="Keep a WebM of the preview")
    recording.add_argument("--record-on-failure", action="store_true",
                           help="Record but keep video only for FAIL or BLOCKED")
    parser.add_argument("--step-delay", type=int, default=0, metavar="MS",
                        help="Pause before each tap in milliseconds (0–10000)")


def replay(page, args, steps, report):
    from playwright.sync_api import expect, TimeoutError as BrowserTimeout

    timeout = args.timeout * 1000
    page.set_default_timeout(timeout)
    origin = f"http://127.0.0.1:{args.port}"
    # The viewer serves the app inline. Never visit a private portal or reuse cookies.
    def restrict(route):
        if route.request.url.split("?", 1)[0] in (origin + "/", origin + "/simulator"):
            route.continue_()
        else:
            route.abort()

    page.context.route("**/*", restrict)
    page.context.route_web_socket("**/*", lambda socket: socket.close())
    response = page.goto(origin + "/", wait_until="domcontentloaded")
    if not response or not response.ok or page.url != origin + "/":
        raise RuntimeError
    viewer = page.frame_locator('iframe[title="SwiftUI simulator"]')
    size = viewer.get_by_role("combobox", name="Screen size", exact=True)
    size.select_option(label=args.mode)
    screen = viewer.get_by_role("main", name=args.mode + " preview", exact=True)
    host = screen.locator("iframe")
    host.wait_for(state="visible")
    app = host.element_handle().content_frame()
    if not app:
        raise RuntimeError
    app.locator("body").wait_for(state="visible")
    app.locator("body").get_by_text(re.compile(r"\S")).first.wait_for(state="visible")
    viewer.get_by_text("Opening app…", exact=True).wait_for(state="hidden")
    # Pin both documents after layout selection. Never rebind a tap after a reset.
    watched = (app, app.parent_frame, page.main_frame)
    interrupted = []

    def changed(frame):
        if frame in watched:
            interrupted.append(True)

    page.on("framenavigated", changed)
    page.on("framedetached", changed)
    report["browser"] = page.context.browser.version
    for index, step in enumerate(steps, 1):
        action, value = next(iter(step.items()))
        row = {"step": index, "action": action, "status": "BLOCKED"}
        report["steps"].append(row)
        if action == "tap" and args.step_delay:
            page.wait_for_timeout(args.step_delay)
        if interrupted or app.is_detached():
            raise RuntimeError
        try:
            if action == "tap":
                app.get_by_role("button", name=value, exact=True).click()
            else:
                wanted = value["equals"] if action == "count" else 1
                text = value["text"] if action == "count" else value
                matches = app.get_by_text(text, exact=True).filter(visible=True)
                row["expected"] = wanted
                expect(matches).to_have_count(wanted, timeout=timeout)
                row["observed"] = matches.count()
                if row["observed"] != wanted:
                    raise AssertionError
        except (AssertionError, BrowserTimeout):
            if interrupted or app.is_detached() or action == "tap":
                raise RuntimeError from None
            row["observed"] = matches.count()
            row["status"] = "FAIL"
            return "FAIL"
        if interrupted or app.is_detached():
            raise RuntimeError
        row["status"] = "PASS"
    return "PASS"


def retain_video(video, folder, report):
    source = Path(video.path())  # Some Playwright versions return a string.
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        if stream.read(4) != b"\x1aE\xdf\xa3":
            raise RuntimeError
        stream.seek(0)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    manifest = {key: report[key] for key in ("mode", "status", "plan_digest", "step_delay_ms")}
    manifest.update(video="recording.webm", sha256=digest.hexdigest(), bytes=source.stat().st_size)
    source.rename(folder / manifest["video"])
    try:
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    except OSError:
        (folder / "manifest.json").unlink(missing_ok=True)
        (folder / manifest["video"]).unlink()
        raise
    report["video"] = manifest["video"]
    report["manifest"] = "manifest.json"


def run(args, root):
    if not 0 <= args.step_delay <= 10000:
        print("BLOCKED invalid step delay")
        return 2
    if not 1024 <= args.port <= 65535 or not 1 <= args.timeout <= 60:
        print("BLOCKED invalid port or timeout")
        return 2
    try:
        if not args.plan.is_file() or args.plan.stat().st_size > 131072:
            raise ValueError
        raw = args.plan.read_bytes()
        steps = validate_plan(json.loads(raw))
    except (ValueError, OSError, RecursionError):
        print("BLOCKED invalid preview plan")
        return 2
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="preview-", dir=root))
    report = {"kind": "cloud-preview", "mode": args.mode, "status": "BLOCKED",
              "plan_digest": hashlib.sha256(raw).hexdigest(), "steps": []}
    recording = args.record or args.record_on_failure
    if recording or args.step_delay:
        report["step_delay_ms"] = args.step_delay
    reason = "install Playwright and Chromium"
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw, tempfile.TemporaryDirectory(dir=folder) as staging:
            options = {} if args.channel == "chromium" else {"channel": "chrome"}
            browser = pw.chromium.launch(**options)
            viewport = {"width": 1100, "height": 940}
            capture = {}
            if recording:
                reason = "check recording setup (python3 -m playwright install ffmpeg)"
                capture = {"record_video_dir": staging, "record_video_size": viewport}
            try:
                context = browser.new_context(viewport=viewport, service_workers="block",
                                              accept_downloads=False, **capture)
                video = None
                try:
                    page = context.new_page()
                    video = page.video
                    if recording and video is None:
                        raise RuntimeError
                    reason = "check viewer, mode, app controls or session reset"
                    result = replay(page, args, steps, report)
                    if recording:
                        page.wait_for_timeout(max(500, args.step_delay))
                    report["status"] = result
                finally:
                    # Closing flushes the encoder. Discard popups and successful
                    # failure-only captures with the private staging directory.
                    context.close()
                    if video and (args.record or report["status"] != "PASS"):
                        previous = reason
                        reason = "check preview video output and available disk space"
                        retain_video(video, folder, report)
                        reason = previous
            finally:
                browser.close()
    except (ImportError, OSError, RuntimeError, AttributeError):
        report["reason"] = reason
    except Exception as exc:
        if not type(exc).__module__.startswith("playwright."):
            raise
        # Playwright errors may contain full URLs, selectors or untrusted page text.
        report["reason"] = reason
    if "reason" in report:
        report["status"] = "BLOCKED"
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["status"], folder, report.get("reason", ""))
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["status"]]
