"""Local WDA driver for simulators and explicitly selected USB iPhones."""

import base64
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess


_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def _run(*args):
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(f"iOS verification failed ({args[0]})") from None


def valid_iphone_udid(value):
    return isinstance(value, str) and bool(re.fullmatch(
        r"(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{16}|[0-9a-fA-F]{40})", value))


def shared_runner(udid):
    """Validate the broker's single USB target before it can start anything."""
    if not valid_iphone_udid(udid):
        raise RuntimeError("Specify an explicit physical iPhone UDID")
    try:
        runner = (Path.home() / ".local/bin/wda-shared").resolve(strict=True)
        configured = runner.with_name("device").read_text().strip()
    except (OSError, UnicodeError, RuntimeError):
        raise RuntimeError("Shared WDA broker configuration unavailable") from None
    if not runner.is_file() or not os.access(runner, os.X_OK):
        raise RuntimeError("Shared WDA broker is not executable")
    if configured.lower() != udid.lower():
        raise RuntimeError("Selected iPhone does not match the shared WDA broker")
    # The broker itself also checks USB via usbmuxd on every request.
    tool = shutil.which("idevice_id")
    if tool and udid.lower().encode() not in _run(tool, "-l").lower().splitlines():
        raise RuntimeError("Selected iPhone is not connected via USB")
    return runner


def _shared_endpoint(udid):
    runner = shared_runner(udid)
    # wda-shared passes its exclusive lock descriptor into the child. A stale
    # environment alone must never allow another process to use this runner.
    try:
        lease = runner.with_name("exclusive").stat()
        for entry in os.listdir("/dev/fd"):
            if entry.isdecimal():
                try:
                    if os.path.samestat(lease, os.fstat(int(entry))):
                        break
                except OSError:
                    continue
        else:
            raise RuntimeError("Missing shared WDA lease")
    except OSError:
        raise RuntimeError("Cannot verify shared WDA lease") from None
    url = os.environ.get("WDA_URL", "")
    match = re.fullmatch(
        r"http://127[.]0[.]0[.]1:([1-9][0-9]{0,4})"
        r"(/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)/?", url)
    if not match or int(match[1]) > 65535:
        raise RuntimeError("Missing or invalid shared WDA endpoint")
    try:
        state = json.loads(runner.with_name("state").read_text())
    except (OSError, ValueError):
        raise RuntimeError("Shared WDA state unavailable") from None
    if (not isinstance(state, dict) or state.get("url") != url
            or type(state.get("pid")) is not int or state["pid"] <= 0):
        raise RuntimeError("Cannot verify shared WDA endpoint")
    return int(match[1]), match[2], str(state["pid"])


_EDITABLE = ("TextField", "SearchField")
_TRUE = ("1", "true", True)
_ELEMENT = "element-6066-11e4-a52e-4f735466cecf"


def _visible_nodes(node):
    if node["type"].endswith("SecureTextField"):
        return
    if node.get("isVisible") in _TRUE:
        rect = node["rect"]
        if rect["width"] > 0 and rect["height"] > 0:
            yield node
    for child in node.get("children", []):
        yield from _visible_nodes(child)


def _node_info(node):
    rect = node["rect"]
    kind = node["type"].removeprefix("XCUIElementType")
    result = {
        "label": str(node.get("label") or ""),
        "id": str(node.get("rawIdentifier") or ""),
        "type": kind,
        "rect": {k: rect[k] for k in ("x", "y", "width", "height")},
        "x": int(rect["x"] + rect["width"] / 2),
        "y": int(rect["y"] + rect["height"] / 2),
    }
    for key, field in (("isEnabled", "enabled"), ("isSelected", "selected")):
        value = node.get(key)
        if value in _TRUE or value in ("0", "false", False):
            result[field] = value in _TRUE
    if kind in _EDITABLE:
        result["value"] = str(node.get("value") or "")
    return result


class IOS:
    def __init__(self, udid, app, port, *, shared=False):
        if not shared and (not isinstance(udid, str) or not _UUID.fullmatch(udid)):
            raise RuntimeError("Specify an explicit iOS simulator UDID")
        if not isinstance(app, str) or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", app):
            raise RuntimeError("Invalid iOS bundle identifier")
        if type(port) is not int or not 1 <= port <= 65535:
            raise RuntimeError("Invalid WDA port")
        self.app, self.port = app, port
        self.session = None
        self.prefix = ""
        if shared:
            self.port, self.prefix, self.pid = _shared_endpoint(udid)
            if self._listener() != self.pid:
                raise RuntimeError("Cannot verify shared WDA listener")
            return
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
            conn.request(method, self.prefix + path, None if body is None else json.dumps(body),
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

    def check_connection(self):
        status = self._request("GET", "/status")
        if (self.session or status.get("sessionId", "") is not None
                or not isinstance(status["value"], dict)
                or status["value"].get("ready") is not True):
            raise RuntimeError("Expected an idle WDA runner")
        if not self.prefix and not status["value"].get("ios", {}).get("simulatorVersion"):
            raise RuntimeError("Expected a simulator WDA runner")

    def launch(self):
        self.check_connection()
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
            try:
                self.close()
            except Exception as exc:
                self.cleanup_error = exc
            raise

    def visible_nodes(self):
        self._foreground()
        try:
            nodes = [_node_info(n) for n in _visible_nodes(self._command("/source?format=json"))]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise RuntimeError("Invalid WDA hierarchy") from None
        self._foreground()
        return nodes

    def snapshot(self):
        nodes = self.visible_nodes()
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

    def scroll(self, direction):
        if direction not in ("up", "down"):
            raise RuntimeError("Invalid scroll direction")
        self._foreground()
        size = self._command("/window/size")
        if not isinstance(size, dict) or any(
            type(size.get(k)) not in (int, float) or not 4 <= size[k] <= 100000
            for k in ("width", "height")
        ):
            raise RuntimeError("Invalid WDA window size")
        x = int(size["width"] / 2)
        top, bottom = int(size["height"] / 4), int(size["height"] * 3 / 4)
        start, end = (bottom, top) if direction == "down" else (top, bottom)
        self._foreground()
        self._command("/wda/dragfromtoforduration", {
            "fromX": x, "fromY": start, "toX": x, "toY": end, "duration": 0.1,
        })

    def _source_target(self, field, value, observed, editable, enabled):
        key = "rawIdentifier" if field == "id" else "label"
        try:
            matches = [_node_info(n) for n in _visible_nodes(self._command("/source?format=json"))
                       if n.get(key) == value and (not editable or
                           n["type"].removeprefix("XCUIElementType") in _EDITABLE)]
            if len(matches) != 1 or (enabled and matches[0].get("enabled") is not True):
                raise RuntimeError("Expected one visible, eligible element")
            target = matches[0]
            if not editable or observed is not None:
                keys = ("id", "label", "type", "rect", "enabled", "value")
                if not isinstance(observed, dict) or any(target.get(k) != observed.get(k) for k in keys):
                    raise RuntimeError("Element changed since observation")
            kind, rect = target["type"], target["rect"]
            if not re.fullmatch("[A-Za-z][A-Za-z0-9]*", kind) or any(
                    type(v) is not int for v in rect.values()):
                raise RuntimeError("Expected a native element with integer bounds")
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
            raise RuntimeError("Invalid WDA hierarchy") from None
        return target

    def _resolve_element(self, selector, observed, *, editable=False, enabled=True):
        if not isinstance(selector, dict) or len(selector) != 1:
            raise RuntimeError("Expected one selector")
        field, value = next(iter(selector.items()))
        if field not in ("id", "label") or not isinstance(value, str) or not value.strip():
            raise RuntimeError("Expected an exact id or label")
        self._foreground()
        target = self._source_target(field, value, observed, editable, enabled)
        kind, rect = target["type"], target["rect"]

        # WDA's id lookup falls back to the label. Bind the raw match by geometry
        # and recheck its accessible name without interpolating user input in XPath.
        geometry = " and ".join(f"@{k}={rect[k]}" for k in ("x", "y", "width", "height"))
        eligibility = "@enabled='true' and " if enabled else ""
        elements = self._command("/elements", {
            "using": "xpath",
            "value": f"//XCUIElementType{kind}[@visible='true' and {eligibility}{geometry}]",
        })
        if not isinstance(elements, list) or len(elements) != 1 or not isinstance(elements[0], dict):
            raise RuntimeError("Cannot uniquely resolve element")
        uid = elements[0].get(_ELEMENT)
        if not isinstance(uid, str) or not _UUID.fullmatch(uid):
            raise RuntimeError("Invalid WDA element identifier")
        path = f"/element/{uid}"
        if observed is None:
            expected = {"name" if field == "id" else "label": value}
        else:
            # A label alone cannot distinguish a replacement at the same bounds.
            expected = {"name": target["id"] or target["label"], "label": target["label"]}
            if editable:
                expected["value"] = target["value"]
        for attr, wanted in expected.items():
            actual = self._command(f"{path}/attribute/{attr}")
            if ("" if actual is None else actual) != wanted:
                raise RuntimeError("Element changed during resolution")
        if observed is not None:
            # Only the JSON source distinguishes raw identifiers from fallback labels.
            self._source_target(field, value, observed, editable, enabled)
        self._foreground()
        return path

    def tap_selector(self, selector, node):
        path = self._resolve_element(selector, node)
        # A stale or interrupted click has an uncertain outcome. Never retry it.
        self._command(path + "/click", {})

    def is_selected(self, selector, node):
        # Most WDA JSON trees omit selection. Ask the resolved element directly.
        path = self._resolve_element(selector, node, enabled=False)
        state = self._command(path + "/selected")
        if type(state) is not bool:
            raise RuntimeError("Unreadable WDA selection state")
        return state

    def enter_text(self, field, value, text, *, observed=None):
        if (field not in ("id", "label") or not isinstance(value, str) or not value.strip()
                or not isinstance(text, str) or not text or not text.isprintable()):
            raise RuntimeError("Expected a selector and printable single-line text")
        path = self._resolve_element({field: value}, observed, editable=True)
        self._command(path + "/clear", {})
        self._foreground()
        self._command(path + "/value", {"text": text})

    def close(self):
        sid, self.session = self.session, None
        if not sid:
            return
        if self._request("GET", "/status").get("sessionId") != sid:
            raise RuntimeError("Cannot verify WDA session ownership during cleanup")
        self._request("DELETE", f"/session/{sid}")
