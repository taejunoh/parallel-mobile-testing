"""Opt-in lifecycle for one reserved virtual target, under the caller's locks."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import time

from android import Android
from ios import IOS


def _run(*args, timeout=15):
    try:
        return subprocess.run(args, check=True, capture_output=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Virtual device command failed or timed out") from None


def _local(path):
    path = Path(path).resolve(strict=True)
    if set(path.parts) & {"Desktop", "Documents", "Mobile Documents", "CloudStorage"}:
        raise RuntimeError("Virtual device data must be outside synced folders")
    return path


def _sim_state(device):
    data = json.loads(_run("xcrun", "simctl", "list", "devices", "-j"))
    rows = [row for runtime, devices in data["devices"].items()
            if ".SimRuntime.iOS-" in runtime for row in devices
            if row["udid"].lower() == device.lower() and row.get("isAvailable") is True]
    if len(rows) != 1 or rows[0]["state"] not in ("Booted", "Shutdown"):
        raise RuntimeError("Expected one available, settled iOS simulator")
    _local(rows[0]["dataPath"])
    return rows[0]["state"]


def _ios(job, state):
    device = job["device"]
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", device):
        raise RuntimeError("Expected a specific simulator UUID")
    state["initial"] = _sim_state(device)
    if state["initial"] == "Shutdown":
        state["cleanup"] = "UNCONFIRMED"
        _run("xcrun", "simctl", "boot", device, timeout=120)
        state["started_here"] = True
    _run("xcrun", "simctl", "bootstatus", device, timeout=120)
    # A preconfigured simulator WDA can lag boot. Never start a second runner.
    deadline = time.monotonic() + 30
    while True:
        try:
            runner = IOS(device, job["app"], job["port"])
            break
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise RuntimeError("Dedicated simulator WDA did not become available") from None
            time.sleep(1)
    runner.check_connection()

    def stop():
        if _sim_state(device) != "Booted":
            raise RuntimeError("Simulator state changed")
        # check_connection pins the original listener PID and requires no session.
        runner.check_connection()
        _run("xcrun", "simctl", "shutdown", device, timeout=60)
        if _sim_state(device) != "Shutdown":
            raise RuntimeError("Simulator shutdown unconfirmed")
    return stop


class _Server(Android):
    """Use the driver's guarded ADB transport before Android has booted."""
    def __init__(self):
        self._target = []

    def emulators(self):
        return {row[0]: row[1] for line in self._adb("devices", "-l").decode().splitlines()
                if len(row := line.split()) >= 2 and re.fullmatch(r"emulator-\d+", row[0])}

    def name(self, serial):
        rows = self._adb("-s", serial, "emu", "avd", "name").decode().splitlines()
        if not rows or rows[0] in ("", "OK") or rows[0].startswith("KO"):
            raise RuntimeError("Cannot identify running AVD")
        return rows[0]


def _launch(avd, port):
    default = Path.home() / ".android"
    user = os.getenv("ANDROID_EMULATOR_HOME") or os.getenv("ANDROID_USER_HOME") or default
    directory = _local(os.getenv("ANDROID_AVD_HOME") or Path(user) / "avd")
    config = _local(directory / (avd + ".ini")).read_text(encoding="utf8")
    paths = [s[5:] for s in config.splitlines() if s.startswith("path=")]
    if len(paths) != 1 or not Path(paths[0]).is_absolute() or not _local(paths[0]).is_dir():
        raise RuntimeError("Expected a configured local AVD data directory")
    if avd not in _run("emulator", "-list-avds").decode().splitlines():
        raise RuntimeError("Requested AVD is unavailable")
    # Pin the AVD directory used in preflight. Do not persist a snapshot or wipe data.
    return subprocess.Popen(
        ["emulator", "-avd", avd, "-port", str(port), "-no-window", "-no-snapshot", "-read-only"],
        env=dict(os.environ, ANDROID_AVD_HOME=str(directory)), start_new_session=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _owns(proc, port):
    listeners = _run("lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN").split()
    if proc.poll() is not None or set(listeners) != {str(proc.pid).encode()}:
        raise RuntimeError("Cannot verify the emulator process owns its console")


def _android(job, state):
    serial, avd = job["device"], job.get("avd")
    if not re.fullmatch(r"emulator-[0-9]{4}", serial) or not isinstance(avd, str) or not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", avd):
        raise RuntimeError("Expected a reviewed emulator serial and AVD name")
    port = int(serial.split("-")[1])
    if port % 2 or not 5554 <= port <= 5682:
        raise RuntimeError("Invalid emulator console port")
    server = _Server()
    rows = server.emulators()
    state["initial"] = "Booted" if serial in rows else "Absent"
    proc = None
    if serial not in rows:
        if any(status != "device" or server.name(other) == avd for other, status in rows.items()):
            raise RuntimeError("Check conflicting AVD or unresolved emulator before boot")
        proc = _launch(avd, port)
        state.update(started_here=True, cleanup="UNCONFIRMED")
    elif rows[serial] != "device":
        raise RuntimeError("Selected emulator is busy or offline")
    deadline = time.monotonic() + 120
    while True:
        if proc and proc.poll() is not None:
            raise RuntimeError("Emulator exited before readiness")
        if server.emulators().get(serial) == "device":
            if server.name(serial) != avd:
                raise RuntimeError("Selected emulator does not match the requested AVD")
            if server._adb("-s", serial, "shell", "getprop", "sys.boot_completed").strip() == b"1":
                break
        if time.monotonic() >= deadline:
            raise RuntimeError("Emulator boot timed out")
        time.sleep(1)
    if proc:
        _owns(proc, port)

    def stop():
        if server.emulators().get(serial) != "device" or server.name(serial) != avd:
            raise RuntimeError("Emulator identity changed")
        Android(serial, job["app"])._foreground()
        _owns(proc, port)
        # Signal only our own live child. Never send emu kill to a recycled serial.
        proc.terminate()
        proc.wait(timeout=30)
        # ADB may briefly keep a stale transport after the owned child exits.
        # Observe only. A reused port must never trigger another termination.
        deadline = time.monotonic() + 10
        while serial in server.emulators():
            if time.monotonic() >= deadline:
                raise RuntimeError("Emulator shutdown unconfirmed")
            time.sleep(0.25)
    return stop


@contextmanager
def managed(job, report):
    if not job.get("manage_virtual"):
        yield
        return
    if job.get("usb") or job.get("transport") or job["platform"] not in ("android", "ios"):
        raise RuntimeError("Managed lifecycle is for virtual targets only")
    state = report["lifecycle"] = dict(initial="unknown", started_here=False, cleanup="PRESERVED")
    stop = None
    try:
        stop = (_ios if job["platform"] == "ios" else _android)(job, state)
        state["ready"] = True
        yield
    finally:
        if state["cleanup"] == "UNCONFIRMED":
            try:
                if stop is None or report.get("cleanup_status") == "BLOCKED":
                    raise RuntimeError("Ownership or driver cleanup uncertain")
                stop()
                state["cleanup"] = "STOPPED"
            except Exception:
                report["cleanup_status"] = "BLOCKED"
                report.setdefault("cleanup_errors", []).append(
                    "Virtual shutdown unconfirmed. Check the reserved target before reuse.")
        if report.get("cleanup_status") != "BLOCKED":
            report["cleanup_status"] = "PASS"
