"""Check a reversible Watch editor via a dedicated iPhone WDA session."""
import argparse
import base64
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import subprocess as sp
import tempfile
import time
from xml.etree import ElementTree as ET

from apple import validate_devices
from qa import exclusive, timestamp

SETTINGS = "com.apple.Preferences"
MIRROR = "com.apple.AccessibilityUIServer"
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Blocked(Exception):
    pass


def require(ok, code):
    if not ok:
        raise Blocked(code)


def ignore_signals():
    for sig in SIGNALS:
        signal.signal(sig, signal.SIG_IGN)


def interrupt(*_):
    # Ignore repeats before raising, so nothing can land between here and restore.
    ignore_signals()
    raise KeyboardInterrupt


def validate(profile):
    fields = {"bundle", "build", "icon", "title", "set", "button"}
    require(isinstance(profile, dict) and set(profile) == fields and
            all(isinstance(v, str) and 0 < len(v.strip()) <= 100 and v.isprintable()
                for v in profile.values()), "invalid_profile")
    require(re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", profile["bundle"])
            and re.search(r"\.(qa|test|probe)[0-9]*($|[.-])", profile["bundle"], re.I)
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", profile["build"])
            and re.search(r"\b(qa|auto|probe|test)\b", profile["icon"], re.I)
            and profile["button"].endswith("× 8 reps"), "qa_profile_required")


def endpoint(phone, watch, profile, scratch):
    def query(name, *cmd):
        path = scratch / name
        sp.run(["xcrun", "devicectl", *cmd, "--timeout", "15", "--json-output", str(path)],
               timeout=25, check=True, capture_output=True)
        return json.loads(path.read_text())["result"]

    devices = query("devices", "list", "devices")["devices"]
    for uid, kind in [(phone, "iPhone"), (watch, "appleWatch")]:
        matched = [d for d in devices if d.get("hardwareProperties", {}).get("udid", "").lower()
                   == uid.lower()]
        require(len(matched) == 1, "destination_unknown")
        hw = matched[0]["hardwareProperties"]
        require(hw["reality"] == "physical" and hw["deviceType"] == kind and
                matched[0]["connectionProperties"]["pairingState"] == "paired", "wrong_destination")
    apps = query("apps", "device", "info", "apps", "--device", phone, "--filter",
                 "bundleIdentifier == '" + profile["bundle"] + "'")["apps"]
    require(len(apps) == 1 and apps[0]["bundleIdentifier"] == profile["bundle"]
            and apps[0].get("builtByDeveloper") is True
            and str(apps[0]["bundleVersion"]) == profile["build"], "wrong_build")
    conn = query("phone", "device", "info", "details", "--device", phone)["connectionProperties"]
    addr = ipaddress.IPv6Address(conn["tunnelIPAddress"])
    require(addr in ipaddress.IPv6Network("fc00::/7") and int(addr) & 65535 == 1, "invalid_tunnel")
    return str(addr)


class WDA:
    def __init__(self, host, sid, reader):
        require(re.fullmatch(r"[a-fA-F0-9-]{36}", sid), "missing_session")
        self.host, self.sid, self.reader = host, sid, reader

    def request(self, path, data=None):
        conn = http.client.HTTPConnection(self.host, 8100, timeout=12)
        try:
            conn.request("GET" if data is None else "POST", path,
                         None if data is None else json.dumps(data), {"Content-Type": "application/json"})
            response = conn.getresponse()
            require(response.status == 200, "wda_error")
            return json.loads(response.read(12_000_000))
        finally:
            conn.close()

    def active(self):
        require(self.request("/status").get("sessionId") == self.sid, "session_changed")
        require(self.request("/wda/locked")["value"] is False, "locked")
        return self.request("/wda/activeAppInfo")["value"]["bundleId"]

    def session(self, app, path, data=None):
        require(self.active() == app, "surface_changed")
        return self.request("/session/" + self.sid + path, data)["value"]

    def tree(self, app=MIRROR):
        return ET.fromstring(self.session(app, "/source?excluded_attributes=accessible,traits"))

    def tap(self, x, y, app=MIRROR):
        self.session(app, "/wda/tap", {"x": x, "y": y})
        time.sleep(1)

    def read(self, reps):
        image = base64.b64decode(self.request("/screenshot")["value"], validate=True)
        try:
            code = sp.run([self.reader, ".145", ".591", ".71", ".297", f"Finish set · {reps} reps"],
                          input=image, capture_output=True, timeout=60).returncode
        except (OSError, sp.TimeoutExpired):
            code = None
        require(code in (0, 1), "vision_unavailable")
        return code == 0

    def ready(self):
        require(self.active() == SETTINGS, "surface_changed")
        self.read(8)

    def matches(self, reps):
        require(self.active() == MIRROR, "mirror_closed")
        return self.read(reps)


def nodes(tree, kind, label):
    return [e for e in tree.iter() if e.tag.endswith(kind) and e.get("label") == label
            and e.get("visible") == "true" and e.get("enabled") != "false"]


def contains(e, x, y):
    return (int(e.get("x")) <= x < int(e.get("x")) + int(e.get("width"))
            and int(e.get("y")) <= y < int(e.get("y")) + int(e.get("height")))


def at(tree, kind, label, x, y):
    return sum(contains(e, x, y) for e in nodes(tree, kind, label)) == 1


class Trial:
    def __init__(self, io, profile, case):
        self.io, self.p, self.case = io, profile, case

    def switch(self):
        switches = nodes(self.io.tree(SETTINGS), "Switch", "Apple Watch Mirroring")
        values = {e.get("value") for e in switches}
        if len(values) == 1 and any(contains(e, 365, 162) for e in switches):
            return values.pop()
        return None

    def restore(self):
        """Only call after this run tried to turn the switch on."""
        end = time.monotonic() + 30
        closes, closed, toggled, last, count = 0, 0, False, None, 0
        while time.monotonic() < end:
            value = None
            try:
                surface = self.io.active()
                if surface == MIRROR:
                    if (closes < 2 and (not closes or time.monotonic() - closed >= 3)
                            and at(self.io.tree(), "Button", "Close", 401, 348)):
                        closes += 1
                        try:
                            self.io.tap(401, 348)
                        finally:
                            closed = time.monotonic()
                elif surface == SETTINGS:
                    value = self.switch()
                    count = count + 1 if value == last else 1
                    if value == "0" and count >= 5:
                        self.case["restored"] = True
                        return
                    if value == "1" and count >= 5 and not toggled:
                        value = None
                        if self.switch() == "1":
                            toggled = True
                            self.io.tap(365, 162, SETTINGS)
            except Blocked as exc:
                if str(exc) == "session_changed":
                    raise
                value = None
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException,
                    ET.ParseError):
                value = None
            last = value
            time.sleep(1)
        raise Blocked("manual_restore_required")

    def launch(self):
        crowns, still = 0, None
        for _ in range(35):
            surface = self.io.active()
            require(surface in (SETTINGS, MIRROR), "unexpected_app")
            frame = None
            if surface == MIRROR:
                tree = self.io.tree()
                icons = nodes(tree, "Icon", self.p["icon"])
                if icons:
                    require(len(icons) == 1, "ambiguous_icon")
                    frame = tuple(int(icons[0].get(k)) for k in ("x", "y", "width", "height"))
                    if frame == still:
                        x, y = frame[0] + frame[2] // 2, frame[1] + frame[3] // 2
                        require(69 < x < 370 and 490 < y < 843, "icon_out_of_view")
                        self.io.tap(x, y)
                        return
                if (crowns < 2 and not any(e.tag.endswith("Icon") or
                        "Connecting" in (e.get("label") or "") for e in tree.iter())
                        and at(tree, "Button", "Digital Crown", 396, 535)):
                    self.io.tap(396, 535)
                    crowns += 1
            still = frame
            time.sleep(1)
        raise Blocked("launch_timeout")

    @staticmethod
    def editor(tree):
        return (nodes(tree, "Other", "Reps") and nodes(tree, "Other", "Weight")
                and any((e.get("label") or "").startswith("Finish set · ")
                        and e.get("visible") == "true" for e in tree.iter())
                and at(tree, "Button", "Close", 110, 523))

    def card(self, recover=False):
        for _ in range(8):
            tree = self.io.tree()
            if self.editor(tree):
                if recover:
                    self.case["draft"] = "unconfirmed"
                    self.io.tap(110, 523)
                    self.case["recovered"] = True
                    recover = False
            elif (len(nodes(tree, "StaticText", self.p["title"])) == 1 and
                  len(nodes(tree, "StaticText", self.p["set"])) == 1 and
                  at(tree, "Button", self.p["button"], 209, 665)):
                return
            time.sleep(.5)
        raise Blocked("card_unconfirmed")

    def open(self):
        self.case["draft"] = "unconfirmed"
        self.io.tap(209, 665)

    def see(self, reps, code):
        for _ in range(3):
            if self.editor(self.io.tree()) and self.io.matches(reps):
                return
            time.sleep(.6)
        raise Blocked(code)

    def edit(self):
        self.card(recover=True)
        self.open()
        for reps in (8, 7, 6):
            self.see(reps, "visual_value_unconfirmed")
            self.case["visual"].append(reps)
            tree = self.io.tree()
            require(self.editor(tree), "editor_changed")
            if reps > 6:
                require(at(tree, "Other", "Reps", 98, 624), "layout_changed")
                self.io.tap(98, 624)
            else:
                self.io.tap(110, 523)
        self.card()
        # Labels can stay at 8 throughout, so only the screen proves the cancel.
        self.open()
        self.see(8, "cancel_not_confirmed")
        self.case["cancel_visual"] = 8
        require(self.editor(self.io.tree()), "editor_changed")
        self.io.tap(110, 523)
        self.card()
        self.case["draft"] = "cancelled"

    def run(self):
        require(self.io.session(SETTINGS, "/window/size") == {"width": 440, "height": 956},
                "wrong_screen")
        require(self.switch() == "0", "switch_not_off")
        self.io.ready()
        handlers = [(sig, signal.getsignal(sig)) for sig in SIGNALS]
        self.case["restored"] = done = False
        try:
            try:
                self.io.tap(365, 162, SETTINGS)
                self.launch()
                self.edit()
            finally:
                ignore_signals()
            done = True
        finally:
            try:
                self.restore()
            except Exception as exc:
                self.case["restore_error"] = str(exc) if isinstance(exc, Blocked) else "driver_error"
                if done:
                    raise
            finally:
                for sig, handler in handlers:
                    signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("phone", "watch", "profile"):
        parser.add_argument("--" + name, required=True)
    for flag in ("physical", "allow-mirroring"):
        parser.add_argument("--" + flag, required=True, action="store_true")
    args = parser.parse_args()
    root = (Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing").resolve()
    if set(root.parts) & {"Desktop", "Documents", "Mobile Documents", "CloudStorage"}:
        parser.error("Use a local artifact root")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="mirror-", dir=root))
    case = dict(status="BLOCKED", reason="preflight", visual=[], recovered=False, draft="none",
                started=timestamp())
    handlers = [(sig, signal.getsignal(sig)) for sig in SIGNALS]
    try:
        try:
            for sig in SIGNALS:
                signal.signal(sig, interrupt)
            validate_devices({"phone": args.phone, "watch": args.watch}, True)
            profile = json.loads(Path(args.profile).read_text())
            validate(profile)
            with exclusive(root, args.phone), exclusive(root, args.watch), tempfile.TemporaryDirectory(dir=folder) as tmp:
                reader = Path(tmp) / "reader"
                sp.run(["swiftc", Path(__file__).with_name("ReadMirror.swift"), "-o", reader],
                       check=True, timeout=180, capture_output=True)
                host = endpoint(args.phone, args.watch, profile, Path(tmp))
                Trial(WDA(host, os.environ.get("PMT_WDA_SESSION", ""), reader), profile, case).run()
                case.update(status="PASS", reason="cancel_verified")
        finally:
            ignore_signals()
    except Blocked as exc:
        case["reason"] = str(exc)
    except (Exception, KeyboardInterrupt):
        case.update(status="BLOCKED", reason="driver_interrupted")
    finally:
        case["ended"] = timestamp()
        report = dict(kind="mirror", source="wda", physical=True, cases=[case], status=case["status"])
        (folder / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        checks = [text for text, needed in (("CHECK MIRRORING", case.get("restored") is False),
                                            ("CHECK WATCH EDIT", case["draft"] == "unconfirmed")) if needed]
        print(folder, case["status"], *checks)
        for sig, handler in handlers:
            signal.signal(sig, handler)
    return 0 if case["status"] == "PASS" else 2


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
