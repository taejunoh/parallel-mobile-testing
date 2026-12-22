"""Check an adapter's recorded physical outage or background trial. No device access."""

import argparse
import json
import os
from pathlib import Path
import re

MODES = {
    "radio": ("connected", {"unreachable"}, 25_000, 2_000),
    "background": ("foreground", {"background", "suspended"}, 600_000, 35_000),
}


class Mismatch(Exception):
    """The record contradicts the expected single delivery outcome."""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def timestamp(value):
    require(type(value) is int and 0 <= value < 2**63, "invalid_timestamp")
    return value


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w.-]{1,128}", value, re.ASCII),
            "invalid_id")
    return value


def observations(data, key, minimum):
    items = data[key]
    require(isinstance(items, list) and len(items) >= minimum, "missing_" + key)
    previous = -1
    for item in items:
        require(isinstance(item, list) and len(item) == 2, "invalid_" + key)
        current = timestamp(item[0])
        require(previous < current, "unordered_" + key)
        previous = current
    return items


def verify(data, mode):
    live, waiting, minimum, gap = MODES[mode]
    item = identifier(data["id"])
    created = timestamp(data["created_ms"])
    samples = observations(data, "samples", 4)
    require(samples[0][1] == samples[-1][1] == live, "missing_live_boundary")
    require(all(s in waiting for _, s in samples[1:-1]), "interrupted_interval")
    require(all(b[0] - a[0] <= gap for a, b in zip(samples, samples[1:])),
            "sampling_gap")
    start, end, restored = samples[1][0], samples[-2][0], samples[-1][0]
    duration = end - start
    require(duration >= minimum, "short_interval")
    if mode == "radio":
        # Independent observation of actual settings, not a WCSession transition.
        off = timestamp(data["radio_off_ms"])
        on = timestamp(data["radio_on_ms"])
        require(samples[0][0] <= off <= start and end <= on <= restored,
                "radio_boundaries_unconfirmed")
        require(start + minimum <= created <= end, "creation_outside_outage")
    else:
        require(created <= start, "creation_after_background")
        on = restored

    # Contradictions the database shows on its own need no delivery log.
    db = observations(data, "db", 3)
    before, stored = False, None
    for at, ids in db:
        require(isinstance(ids, list), "invalid_db")
        if len(ids) > 1:
            raise Mismatch("duplicate_rows")
        if ids and identifier(ids[0]) != item:
            raise Mismatch("different_row_id")
        if ids:
            if at < on:
                raise Mismatch("premature_storage")
            if stored is None:
                stored = at
        elif stored is not None:
            raise Mismatch("row_disappeared")
        elif max(created, start, on - gap) <= at < on:
            before = True

    deliveries = observations(data, "deliveries", 1)
    for at, incoming in deliveries:
        require(at >= created, "delivery_before_creation")
        if identifier(incoming) != item:
            raise Mismatch("different_delivery_id")
        if mode == "radio" and at < on:
            raise Mismatch("delivery_before_reconnect")
    retries = [at for at, _ in deliveries if at >= on]
    # Every row seen is this event's, so no stored time means only empty queries.
    if retries and stored is None and db[-1][0] >= retries[0] + 35_000:
        raise Mismatch("row_never_saved")
    if mode == "background":
        require(deliveries[0][0] <= start, "missing_held_delivery")
    require(retries, "missing_recovery_delivery")
    if stored is not None and stored < retries[0]:
        raise Mismatch("premature_storage")

    require(before, "missing_pre_recovery_db")
    require(stored is not None, "missing_saved_row")
    require(db[-1][0] >= max(stored + 35_000, restored, deliveries[-1][0]),
            "missing_settled_db")
    return {"status": "PASS", "reason": "verified_trace", "observed_ms": duration,
            "deliveries": len(deliveries), "settled_ms": db[-1][0] - stored}


def unique_fields(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate_key")
    return obj


def check(path):
    report = dict(kind="continuity", physical=False, mode="unknown", source="adapter")
    case = {"status": "BLOCKED", "reason": "invalid_evidence"}
    try:
        require(not path.is_symlink() and path.is_file()
                and path.stat().st_size <= 8 * 1024 * 1024, "invalid_file")
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
        require(isinstance(data, dict) and data.get("physical") is True
                and data.get("source") == "adapter"
                and data.get("clock") == "monotonic_ms", "physical_trace_required")
        require(data["mode"] in MODES, "invalid_mode")
        report.update(physical=True, mode=data["mode"])
        case = verify(data, data["mode"])
    except Mismatch as error:
        case.update(status="FAIL", reason=str(error))
    except (OSError, TypeError, KeyError, RecursionError, UnicodeError, json.JSONDecodeError):
        pass
    except ValueError as error:
        # Only publish our own stable reason codes, never parser messages or IDs.
        if re.fullmatch("[a-z_]+", str(error)):
            case["reason"] = str(error)
    return {**report, "status": case["status"], "cases": [case]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    if set(out.parts) & {"Documents", "Desktop", "Mobile Documents", "CloudStorage"}:
        parser.error("Use a non-synced local directory")
    os.umask(0o077)
    try:
        out.mkdir(mode=0o700)
        result = check(args.evidence)
        (out / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    except OSError:
        parser.error("Use a new output directory under an existing writable parent")
    print(result["mode"], result["status"], result["cases"][0]["reason"])
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
