"""ADB driver restricted to an explicitly selected Android emulator."""

import re
import subprocess
import uuid
import time
import xml.etree.ElementTree as ET


class Android:
    def __init__(self, serial, app):
        if not isinstance(serial, str) or not re.fullmatch(r"emulator-[0-9]+", serial):
            raise RuntimeError("Specify an emulator-N serial")
        if not isinstance(app, str) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", app
        ):
            raise RuntimeError("Invalid Android package name")
        self.serial = serial
        self.app = app
        if self._adb("get-state").strip() != b"device":
            raise RuntimeError("Android emulator is unavailable")
        if not any(self._adb("shell", "getprop", key).strip() == b"1"
                   for key in ("ro.kernel.qemu", "ro.boot.qemu")):
            raise RuntimeError("Target is not a verified emulator")

    def _adb(self, *args):
        try:
            return subprocess.run(
                ["adb", "-s", self.serial, *args], check=True,
                capture_output=True, timeout=30,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"ADB command failed ({args[0]})") from exc

    def _foreground(self):
        for _ in range(12):
            windows = self._adb("shell", "dumpsys", "window").decode(errors="replace")
            focus = re.search(r"(?m)^\s*mCurrentFocus=([^\n]*)", windows)
            if focus and focus[1].strip() not in ("null", ""):
                break
            time.sleep(0.25)
        if not focus or not re.search(r"\s" + re.escape(self.app) + "/", focus[1]):
            raise RuntimeError("Target app does not have window focus")

    def launch(self):
        result = self._adb(
            "shell", "cmd", "package", "resolve-activity", "--brief",
            "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
            self.app,
        ).decode(errors="replace").splitlines()
        if not result or not re.fullmatch(re.escape(self.app) + r"/[a-zA-Z0-9_.$]+", result[-1]):
            raise RuntimeError("Cannot resolve launcher activity for target app")
        component = result[-1].replace("$", r"\$")
        status = self._adb("shell", "am", "start", "-W", "-n", component)
        if not re.search(rb"(?m)^Status: ok\s*$", status):
            raise RuntimeError("Activity launch failed")
        self._foreground()

    def snapshot(self):
        self._foreground()
        path = f"/data/local/tmp/qa-{uuid.uuid4().hex}.xml"
        try:
            self._adb("shell", "uiautomator", "dump", path)
            xml = self._adb("exec-out", "cat", path)
        finally:
            self._adb("shell", "rm", "-f", path)
        try:
            root = ET.fromstring(xml)
        except ET.ParseError as exc:
            raise RuntimeError("Invalid UI Automator dump") from exc
        if root.tag != "hierarchy":
            raise RuntimeError("Missing UI Automator hierarchy")
        nodes = []
        for node in root.iter("node"):
            if node.get("package") != self.app or node.get("password") == "true":
                continue
            bounds = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", ""))
            if not bounds:
                continue
            left, top, right, bottom = map(int, bounds.groups())
            if right <= left or bottom <= top:
                continue
            nodes.append({
                "label": node.get("text") or node.get("content-desc", ""),
                "id": node.get("resource-id", ""),
                "x": (left + right) // 2, "y": (top + bottom) // 2,
            })
        self._foreground()
        png = self._adb("exec-out", "screencap", "-p")
        self._foreground()
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Invalid Android screenshot")
        return png, nodes

    def tap(self, x, y):
        if any(type(value) is not int or value < 0 for value in (x, y)):
            raise RuntimeError("Expected non-negative integer coordinates")
        self._foreground()
        self._adb("shell", "input", "tap", str(x), str(y))
