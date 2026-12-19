"""Local simulator driver for an exclusive, already running Appium WDA runner."""

import base64
import http.client
import json
import re
import subprocess


_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _run(*args):
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(f"Simulator verification failed ({args[0]})") from None


def _nodes(node):
    if node["type"].endswith("SecureTextField"):
        return
    if node.get("isVisible") in ("1", "true", True):
        rect = node["rect"]
        if rect["width"] > 0 and rect["height"] > 0:
            yield {
                "label": str(node.get("label") or ""),
                "id": str(node.get("rawIdentifier") or ""),
                "x": int(rect["x"] + rect["width"] / 2),
                "y": int(rect["y"] + rect["height"] / 2),
            }
    for child in node.get("children", []):
        yield from _nodes(child)


class IOS:
    def __init__(self, udid, app, port):
        if not isinstance(udid, str) or not _UUID.fullmatch(udid):
            raise RuntimeError("Specify an explicit iOS simulator UDID")
        if not isinstance(app, str) or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", app):
            raise RuntimeError("Invalid iOS bundle identifier")
        if type(port) is not int or not 1 <= port <= 65535:
            raise RuntimeError("Invalid WDA port")
        self.app, self.port = app, port
        self.session = None
        devices = json.loads(_run("xcrun", "simctl", "list", "devices", "booted", "-j"))["devices"]
        if not any(
            d["udid"].upper() == udid.upper() and d["state"] == "Booted"
            for runtime, group in devices.items() if ".SimRuntime.iOS-" in runtime
            for d in group
        ):
            raise RuntimeError("Selected iOS Simulator is not booted")
        self.pid = self._listener()
        # Never log the runner environment, including on verification failure.
        command = _run("/bin/ps", "eww", "-p", self.pid, "-o", "command=")
        ids = re.findall(rb"(?<!\S)SIMULATOR_UDID=(\S+)", command)
        if [v.upper() for v in ids] != [udid.upper().encode()]:
            raise RuntimeError("Cannot verify WDA listener belongs to selected simulator")

    def _listener(self):
        pids = set(_run("/usr/sbin/lsof", "-nP", "-t", f"-iTCP:{self.port}",
                        "-sTCP:LISTEN").split())
        if len(pids) != 1 or not next(iter(pids)).isdigit():
            raise RuntimeError("Expected one local WDA listener")
        return pids.pop().decode("ascii")

    def _request(self, method, path, body=None):
        # Direct HTTPConnection never follows redirects or uses proxy variables.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=45)
        try:
            conn.connect()
            if self._listener() != self.pid:
                raise RuntimeError("WDA listener changed")
            conn.request(method, path, None if body is None else json.dumps(body),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"WDA returned HTTP {response.status}")
            result = json.loads(response.read())
            if not isinstance(result, dict) or "value" not in result:
                raise RuntimeError("Invalid WDA response")
            return result
        except (OSError, http.client.HTTPException, ValueError):
            raise RuntimeError("WDA communication failed") from None
        finally:
            conn.close()

    def _command(self, path, body=None):
        if not self.session:
            raise RuntimeError("No active WDA session")
        return self._request("GET" if body is None else "POST",
                             f"/session/{self.session}{path}", body)["value"]

    def _foreground(self):
        if self._command("/wda/activeAppInfo").get("bundleId") != self.app:
            raise RuntimeError("Target app is not in foreground")

    def launch(self):
        status = self._request("GET", "/status")
        if (self.session or status.get("sessionId", "") is not None
                or status["value"].get("ready") is not True
                or not status["value"].get("ios", {}).get("simulatorVersion")):
            raise RuntimeError("Expected an idle simulator WDA runner")
        result = self._request("POST", "/session", {"capabilities": {"alwaysMatch": {
            "bundleId": self.app, "forceAppLaunch": False, "shouldTerminateApp": False,
        }}})
        sid = result.get("sessionId")
        if not isinstance(sid, str) or not _UUID.fullmatch(sid):
            raise RuntimeError("Invalid WDA session identifier")
        self.session = sid
        try:
            self._foreground()
            self._command("/appium/settings", {"settings": {"screenshotQuality": 0}})
        except Exception:
            self.close()
            raise

    def snapshot(self):
        self._foreground()
        try:
            nodes = list(_nodes(self._command("/source?format=json")))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise RuntimeError("Invalid WDA hierarchy") from None
        self._foreground()
        try:
            png = base64.b64decode(self._command("/screenshot"), validate=True)
        except (ValueError, TypeError):
            raise RuntimeError("Invalid WDA screenshot") from None
        self._foreground()
        if not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Expected a PNG screenshot")
        return png, nodes

    def tap(self, x, y):
        if any(type(v) is not int or v < 0 for v in (x, y)):
            raise RuntimeError("Expected non-negative integer coordinates")
        self._foreground()
        self._command("/wda/tap", {"x": x, "y": y})

    def close(self):
        if self.session:
            self._request("DELETE", f"/session/{self.session}")
            self.session = None
