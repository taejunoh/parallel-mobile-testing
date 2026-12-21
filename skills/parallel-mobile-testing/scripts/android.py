"""ADB driver restricted to a selected emulator or explicitly authorized USB test device."""

import os
import re
import socket
import subprocess
import uuid
import time
import xml.etree.ElementTree as ET


def valid_usb_serial(serial):
    return (isinstance(serial, str)
            and not serial.lower().startswith(("emulator-", "adb-"))
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", serial) is not None)


class Android:
    def __init__(self, serial, app, *, physical=False):
        if type(physical) is not bool:
            raise RuntimeError("Expected explicit boolean device mode")
        if physical:
            if not valid_usb_serial(serial):
                raise RuntimeError("Specify an authorized USB test device serial")
        elif not isinstance(serial, str) or not re.fullmatch(r"emulator-[0-9]+", serial):
            raise RuntimeError("Specify an emulator-N serial")
        if not isinstance(app, str) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", app
        ):
            raise RuntimeError("Invalid Android package name")
        self.serial = serial
        self.app = app
        self._target = ["-s", serial]
        if physical:
            # Bind all actions to the connection just inspected. A reconnected
            # device must pass a fresh preflight, even if its serial is identical.
            self._target = []
            rows = [line.split() for line in self._adb("devices", "-l").splitlines()
                    if line.split()[:1] == [serial.encode("ascii")]]
            if (len(rows) != 1 or rows[0][1:2] != [b"device"]
                    or not any(re.fullmatch(rb"usb:[^ ]+", f) for f in rows[0][2:])):
                raise RuntimeError("Expected one authorized USB test device")
            ids = [f[13:] for f in rows[0][2:] if f.startswith(b"transport_id:")]
            if len(ids) != 1 or not re.fullmatch(rb"[1-9][0-9]*", ids[0]):
                raise RuntimeError("Cannot identify a unique USB transport")
            self._target = ["-t", ids[0].decode("ascii")]
        if self._adb("get-state").strip() != b"device":
            raise RuntimeError("Android target is unavailable")
        qemu = (self._adb("shell", "getprop", key).strip()
                for key in ("ro.kernel.qemu", "ro.boot.qemu"))
        if physical:
            if any(flag not in (b"", b"0") for flag in qemu):
                raise RuntimeError("Unexpected emulator flag on USB device")
        elif b"1" not in qemu:
            raise RuntimeError("Target is not a verified emulator")

    def _ready_port(self):
        # A normal adb command may start a missing server or restart a mismatched one.
        # Probe the existing local listener directly before each CLI invocation.
        host = os.getenv("ANDROID_ADB_SERVER_ADDRESS", "127.0.0.1")
        port = os.getenv("ANDROID_ADB_SERVER_PORT", "5037")
        endpoint = os.getenv("ADB_SERVER_SOCKET")
        if endpoint:
            match = re.fullmatch(r"tcp:(?:(localhost|127[.]0[.]0[.]1):)?([0-9]{1,5})", endpoint)
            if not match:
                raise RuntimeError("Expected a local TCP ADB server")
            host, port = match[1] or "127.0.0.1", match[2]
        if (host not in ("localhost", "127.0.0.1") or
                not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535):
            raise RuntimeError("Expected a local TCP ADB server")
        try:
            with socket.create_connection(("127.0.0.1", int(port)), timeout=2) as conn:
                conn.sendall(b"000chost:version")
                with conn.makefile("rb") as stream:
                    reply = stream.read(12)
        except OSError as exc:
            raise RuntimeError("An existing local ADB server is required") from exc
        if not re.fullmatch(rb"OKAY0004[0-9a-fA-F]{4}", reply):
            raise RuntimeError("Invalid ADB server response")
        if not hasattr(self, "_client_version"):
            version = subprocess.run(["adb", "version"], check=True,
                                     capture_output=True, timeout=5).stdout
            match = re.search(rb"Android Debug Bridge version 1[.]0[.]([0-9]+)", version)
            if not match:
                raise RuntimeError("Cannot verify ADB client version")
            self._client_version = int(match[1])
        if int(reply[8:], 16) != self._client_version:
            raise RuntimeError("ADB version mismatch. Leave the existing server running.")
        return port

    def _adb(self, *args):
        try:
            return subprocess.run(
                ["adb", "-H", "127.0.0.1", "-P", self._ready_port(), *self._target, *args], check=True,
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
        if self._adb("shell", "getprop", "sys.boot_completed").strip() != b"1":
            raise RuntimeError("Android target has not finished booting")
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

    def _nodes(self):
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
            if node.get("package") != self.app or node.get("visible-to-user") == "false":
                continue
            bounds = re.fullmatch(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]", node.get("bounds", ""))
            if not bounds:
                continue
            left, top, right, bottom = map(int, bounds.groups())
            if right <= left or bottom <= top:
                continue
            nodes.append((node, {
                "label": node.get("text") or node.get("content-desc", ""),
                "id": node.get("resource-id", ""),
                "x": (left + right) // 2, "y": (top + bottom) // 2,
            }))
        return nodes

    def _screenshot(self):
        self._foreground()
        png = self._adb("exec-out", "screencap", "-p")
        self._foreground()
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Invalid Android screenshot")
        return png

    def visible_nodes(self):
        return [info for node, info in self._nodes() if node.get("password") != "true"]

    def snapshot(self):
        nodes = self.visible_nodes()
        return self._screenshot(), nodes

    def _dimensions(self):
        png = self._screenshot()
        if len(png) < 24 or png[12:16] != b"IHDR":
            raise RuntimeError("Missing Android screenshot dimensions")
        width = int.from_bytes(png[16:20], "big")
        height = int.from_bytes(png[20:24], "big")
        if min(width, height) < 4:
            raise RuntimeError("Invalid Android screenshot dimensions")
        return width, height

    def scroll(self, direction):
        if direction not in ("down", "up"):
            raise RuntimeError("Expected down or up")
        width, height = self._dimensions()
        x = str(width // 2)
        start, end = str(height * 3 // 4), str(height // 4)
        if direction == "up":
            start, end = end, start
        self._foreground()
        self._adb("shell", "input", "swipe", x, start, x, end, "350")

    def _edit_target(self, field, value):
        hits = [(node, info) for node, info in self._nodes() if info[field] == value]
        if len(hits) != 1:
            raise RuntimeError("Expected one visible input target")
        node, info = hits[0]
        if (node.get("class") != "android.widget.EditText" or node.get("enabled") != "true"
                or node.get("password") != "false" or node.get("text") != ""):
            raise RuntimeError("Expected an empty, enabled, non-password EditText")
        width, height = self._dimensions()
        if not (0 <= info["x"] < width and 0 <= info["y"] < height):
            raise RuntimeError("Input target is off screen")
        return node, info

    def enter_text(self, field, value, text):
        if field not in ("id", "label") or not isinstance(value, str) or not value.strip():
            raise RuntimeError("Expected an exact nonempty id or label")
        if not isinstance(text, str) or not re.fullmatch(r"[a-zA-Z0-9 ]+", text):
            raise RuntimeError("Android input supports ASCII letters, digits and spaces only")
        node, info = self._edit_target(field, value)
        if node.get("focused") != "true":
            self.tap(info["x"], info["y"])
            node, current = self._edit_target(field, value)
            if node.get("focused") != "true" or current["id"] != info["id"]:
                raise RuntimeError("Cannot verify input target focus")
        self._foreground()
        self._adb("shell", "input", "text", text.replace(" ", "%s"))

    def tap(self, x, y):
        if any(type(value) is not int or value < 0 for value in (x, y)):
            raise RuntimeError("Expected non-negative integer coordinates")
        self._foreground()
        self._adb("shell", "input", "tap", str(x), str(y))
