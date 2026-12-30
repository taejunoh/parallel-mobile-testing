"""ADB driver for a selected emulator or authorized USB or wireless test device."""

import hashlib
import ipaddress
import os
import re
import socket
import subprocess
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path


def valid_usb_serial(serial):
    return (isinstance(serial, str)
            and not serial.lower().startswith(("emulator-", "adb-"))
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", serial) is not None)


class Android:
    def __init__(self, serial, app, *, physical=False, wireless=False):
        if type(physical) is not bool or type(wireless) is not bool or (physical and wireless):
            raise RuntimeError("Expected explicit boolean device mode")
        if physical or wireless:
            if not valid_usb_serial(serial):
                raise RuntimeError("Specify an authorized hardware serial")
        elif not isinstance(serial, str) or not re.fullmatch(r"emulator-[0-9]+", serial):
            raise RuntimeError("Specify an emulator-N serial")
        if not isinstance(app, str) or not re.fullmatch(
            r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", app
        ):
            raise RuntimeError("Invalid Android package name")
        self.serial = serial
        self.app = app
        self._target = ["-s", serial]
        if wireless:
            address = self._wireless_target()
        elif physical:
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
        if physical or wireless:
            if any(flag not in (b"", b"0") for flag in qemu):
                raise RuntimeError("Unexpected emulator flag on physical device")
        elif b"1" not in qemu:
            raise RuntimeError("Target is not a verified emulator")

        if wireless and address:
            self._remember_address(address)

    def _address_file(self):
        folder = Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing/wireless"
        if folder.resolve() != folder or not folder.exists():
            return None
        info = folder.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            return None
        return folder / hashlib.sha256(self.serial.encode()).hexdigest()

    def _last_address(self):
        try:
            path = self._address_file()
            if path and not path.is_symlink() and path.is_file():
                return path.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            pass
        return None

    def _remember_address(self, address):
        # A missing or unsafe cache must never prevent using a verified device.
        folder = Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing/wireless"
        try:
            if folder.resolve() != folder:
                return
            folder.mkdir(parents=True, mode=0o700, exist_ok=True)
            path = self._address_file()
            if path:
                with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
                    tmp.write(address.encode("ascii"))
                try:
                    os.replace(tmp.name, path)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
        except OSError:
            pass

    def _wireless_target(self):
        # The adb transport serial is a service name or IP:port, not the
        # permanent hardware serial. Never probe arbitrary attached phones.
        self._target = []
        instance = r"adb-" + re.escape(self.serial) + r"-[A-Za-z0-9]+"
        service = "_adb-tls-connect._tcp"
        alias = re.compile(instance + r"[.]" + re.escape(service) + r"[.]?")

        def devices():
            return [line.split() for line in self._adb("devices", "-l").decode(
                errors="replace").splitlines() if line.strip()]

        def bind(rows, address=None):
            candidates = [row for row in rows if row[1:2] != ["offline"]
                          and (alias.fullmatch(row[0]) or row[0] == address)]
            if not candidates:
                return False
            if len(candidates) != 1:
                raise RuntimeError("Ambiguous wireless transports for the selected device")
            row = candidates[0]
            ids = [field[13:] for field in row[2:] if field.startswith("transport_id:")]
            if (row[1:2] != ["device"] or any(f.startswith("usb:") for f in row[2:])
                    or len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]*", ids[0])):
                raise RuntimeError("Expected one authorized, online wireless transport")
            self._target = ["-t", ids[0]]
            if (self._adb("get-serialno").strip() != row[0].encode()
                    or self._adb("shell", "getprop", "ro.serialno").strip() != self.serial.encode()):
                raise RuntimeError("Wireless device identity mismatch")
            return True

        def valid_address(address, *, attached=False):
            if not address:
                return False
            host, _, port = address.partition(":")
            try:
                ip = ipaddress.IPv4Address(host)
            except ValueError:
                return False
            if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
                return False
            # A trusted existing local tunnel can carry a physical device.
            # Never issue adb connect to loopback or create a tunnel ourselves.
            if attached and host == "127.0.0.1":
                return True
            return any(ip in ipaddress.IPv4Network(net) for net in
                       ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

        rows = devices()
        last = os.getenv("PMT_ANDROID_LAST_ADDRESS") or self._last_address()
        known = last if valid_address(last, attached=True) else None
        if bind(rows, known):
            return known if any(row[0] == known and row[1:2] == ["device"] for row in rows) else None
        try:
            listing = self._adb("mdns", "services").decode(errors="replace")
        except RuntimeError as exc:
            if not isinstance(exc.__cause__, subprocess.SubprocessError):
                raise
            listing = ""
        addresses = {fields[2] for line in listing.splitlines()
                     if len(fields := line.split()) == 3 and re.fullmatch(instance, fields[0])
                     and fields[1] in (service, service + ".")}
        if len(addresses) > 1:
            raise RuntimeError("Ambiguous wireless discovery for the selected device")
        address = next(iter(addresses), None) or (last if valid_address(last) else None)
        if not address:
            raise RuntimeError("No wireless endpoint found. Check wireless debugging and connection address")
        if not valid_address(address):
            raise RuntimeError("Expected a private LAN IPv4 address and connection port")
        if bind(rows, address):
            return address
        # adb connect can return success even if authentication failed.
        self._adb("connect", address)
        for attempt in range(3):
            if attempt:
                time.sleep(0.3)
            if bind(devices(), address):
                return address
        raise RuntimeError("Wireless reconnect failed. Check wireless debugging and connection address")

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
        captured = False
        try:
            self._adb("shell", "uiautomator", "dump", path)
            xml = self._adb("exec-out", "cat", path)
            captured = True
        finally:
            try:
                self._adb("shell", "rm", "-f", path)
            except RuntimeError as exc:
                self.cleanup_error = exc
                if captured:
                    raise RuntimeError("UI dump cleanup incomplete") from exc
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
            info = {
                "label": node.get("text") or node.get("content-desc", ""),
                "id": node.get("resource-id", ""),
                "x": (left + right) // 2, "y": (top + bottom) // 2,
            }
            if node.get("class"):
                info["type"] = node.get("class")
            for state in ("enabled", "selected"):
                if node.get(state) in ("true", "false"):
                    info[state] = node.get(state) == "true"
            nodes.append((node, info))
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

    def enter_text(self, field, value, text, *, observed=None):
        if field not in ("id", "label") or not isinstance(value, str) or not value.strip():
            raise RuntimeError("Expected an exact nonempty id or label")
        if not isinstance(text, str) or not re.fullmatch(r"[a-zA-Z0-9 ]+", text):
            raise RuntimeError("Android input supports ASCII letters, digits and spaces only")
        node, info = self._edit_target(field, value)
        if observed is not None and info != observed:
            raise RuntimeError("Input changed since observation")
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
