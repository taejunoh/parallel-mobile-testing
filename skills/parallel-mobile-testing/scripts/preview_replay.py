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


def run(args, root):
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
    reason = "install Playwright and Chromium"
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            options = {} if args.channel == "chromium" else {"channel": "chrome"}
            browser = pw.chromium.launch(**options)
            try:
                reason = "check viewer, mode, app controls or session reset"
                page = browser.new_page(viewport={"width": 1100, "height": 940},
                                        service_workers="block", accept_downloads=False)
                result = replay(page, args, steps, report)
            finally:
                browser.close()
        report["status"] = result
    except (ImportError, OSError, RuntimeError, AttributeError):
        report["reason"] = reason
    except Exception as exc:
        if not type(exc).__module__.startswith("playwright."):
            raise
        # Playwright errors may contain full URLs, selectors or untrusted page text.
        report["reason"] = reason
    (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report["status"], folder, report.get("reason", ""))
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["status"]]
