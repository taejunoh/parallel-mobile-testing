"""Read-only, destination-scoped Apple diagnostics. Do not persist raw device data."""

import json
import re
import subprocess as sp


class Preflight(ValueError):
    """A preflight reason that is sanitized and safe to print."""


def phone_storage(uid, minimum_mib):
    """Query immediate free space, never count an estimated purgeable amount."""
    result = dict(status="UNKNOWN", free_bytes=None, minimum_mib=minimum_mib)
    try:
        raw = sp.check_output(
            ["ideviceinfo", "-u", uid, "-q", "com.apple.disk_usage",
             "-k", "AmountDataAvailable"], timeout=10, stderr=sp.DEVNULL
        ).strip()
    except (OSError, sp.SubprocessError):
        return result
    if not re.fullmatch(rb"[0-9]{1,20}", raw):
        return result
    free = int(raw)
    result.update(free_bytes=free, status="PASS" if free >= minimum_mib * 1048576 else "BLOCKED")
    return result


def failure(stderr):
    """Keep nested error codes, but not identifiers or the original diagnostic text."""
    text = (stderr or b"").decode(errors="replace")
    codes = []
    for name, code in [
        ("CoreDeviceError", 4016),
        ("RemotePairingError", 1007),
        ("RemotePairingError", 1034),
    ]:
        if re.search(rf"\b{name}\s*(?:\(errorCode:\s*|error\s+|Code=){code}\b", text):
            codes.append(code)
    if 1034 in codes:
        reason = "bluetooth_timeout"
    elif 1007 in codes:
        reason = "bluetooth_invalidated_before_tunnel"
    elif 4016 in codes:
        reason = "required_device_state_unavailable"
    else:
        reason = "device_query_failed"
    result = dict(reason=reason, codes=codes)
    if "remoteServiceDiscoveryTrustedConnectivityAvailable" in text:
        result["trusted_connectivity_required"] = True
    return result


def query(role, uid, name, scratch):
    target = scratch / f"{role}-{name}.json"
    try:
        sp.run(
            ["xcrun", "devicectl", "device", "info", name, "--device", uid,
             "--timeout", "15", "--json-output", str(target)],
            check=True, timeout=25, stdout=sp.PIPE, stderr=sp.PIPE,
        )
        data = json.loads(target.read_text())["result"]
        if not isinstance(data, dict):
            raise ValueError()
        return data, None
    except sp.CalledProcessError as exc:
        return None, failure((exc.stdout or b"") + b"\n" + (exc.stderr or b""))
    except sp.TimeoutExpired:
        return None, dict(reason="query_timeout")
    except (OSError, KeyError, ValueError, TypeError):
        return None, dict(reason="query_unavailable")


def observed(value, expected):
    if type(value) is not type(expected):
        return "UNKNOWN"
    return "PASS" if value == expected else "BLOCKED"


def diagnose(role, uid, scratch, minimum_mib=None):
    checks = dict.fromkeys(("identity", "pairing", "developer_mode", "tunnel",
                            "developer_services", "unlocked"), "UNKNOWN")
    result = dict(status="BLOCKED", checks=checks, errors={})
    data, err = query(role, uid, "details", scratch)
    if err:
        result["errors"]["details"] = err
        return result
    hw, props, conn = (data.get(key) for key in (
        "hardwareProperties", "deviceProperties", "connectionProperties"))
    if not all(isinstance(v, dict) for v in (hw, props, conn)):
        result["errors"]["details"] = dict(reason="unrecognized_device_format")
        return result
    if (str(hw.get("udid", "")).lower() != uid.lower() or hw.get("reality") != "physical"
            or hw.get("deviceType") != {"phone": "iPhone", "watch": "appleWatch"}[role]):
        checks["identity"] = "BLOCKED"
        return result
    checks["identity"] = "PASS"
    checks["pairing"] = observed(conn.get("pairingState"), "paired")
    checks["developer_mode"] = observed(props.get("developerModeStatus"), "enabled")
    checks["tunnel"] = observed(conn.get("tunnelState"), "connected")
    checks["developer_services"] = observed(props.get("ddiServicesAvailable"), True)
    if checks["pairing"] != "PASS" or checks["developer_mode"] != "PASS":
        return result
    # A lock query can expose a failed tunnel handshake even when details show
    # paired. A timeout is not proof of a locked device or a missing image.
    lock, err = query(role, uid, "lockState", scratch)
    if err:
        result["errors"]["lockState"] = err
    else:
        checks["unlocked"] = observed(lock.get("passcodeRequired"), False)
        if checks["tunnel"] != "PASS" and "tunnelState" in conn:
            # The lock query can itself bring the tunnel up, so read it once more.
            again, _ = query(role, uid, "details", scratch)
            hw2, conn2 = (again.get(key) if again else None
                          for key in ("hardwareProperties", "connectionProperties"))
            if (isinstance(hw2, dict) and isinstance(conn2, dict)
                    and str(hw2.get("udid", "")).lower() == uid.lower()):
                checks["tunnel"] = observed(conn2.get("tunnelState"), "connected")
    if role == "phone" and (minimum_mib is not None or checks["unlocked"] == "PASS"):
        storage = phone_storage(uid, minimum_mib or 0)
        result["storage"] = storage
        if minimum_mib is not None:
            checks["storage"] = storage["status"]
    # Older devicectl formats omit tunnelState. Retain existing compatibility
    # only with working DDI and affirmative unlocked evidence.
    if "tunnelState" not in conn:
        result["tunnel_omitted"] = True
    if all(v == "PASS" or (k == "tunnel" and "tunnelState" not in conn)
           for k, v in checks.items()):
        result["status"] = "READY"
    return result


def physical_preflight(devices, scratch, health, minimum_mib=None):
    problems = []
    for role, uid in devices.items():
        item = health[role] = diagnose(role, uid, scratch, minimum_mib)
        if item["status"] != "READY":
            checks = item["checks"]
            if checks["unlocked"] == "BLOCKED":
                problems.append(f"Unlock the {role}")
            elif item["errors"]:
                problems.append(role + " " + next(iter(item["errors"].values()))["reason"])
            else:
                problems.append(role + " check " + ", ".join(
                    k for k, value in checks.items() if value != "PASS"
                    and not (k == "tunnel" and item.get("tunnel_omitted"))))
    if problems:
        raise Preflight(". ".join(problems))
