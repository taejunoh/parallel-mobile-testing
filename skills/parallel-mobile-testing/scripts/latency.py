"""Compare one tap followed by a confirmed transition in matched replay reports."""
import argparse
import json
import math
from pathlib import Path
import re
import statistics

from assertions_ui import validate
from compare import FIELDS, known, read


def sample(path, step):
    rows = read(path)
    if len(rows) != 1:
        raise ValueError
    row, = rows
    run = row.get("run_id")
    if (not isinstance(run, str) or not re.fullmatch("[0-9a-f]{32}", run)
            or row["status"] != "PASS" or row.get("test_status") != "PASS"
            or row.get("cleanup_status") not in ("PASS", "NOT_NEEDED")
            or any(not known(row, field) for field in FIELDS)
            or row.get("explore") or row.get("check_connection") or "report" in row or "runs" in row
            or row.get("capture_mode") != {"screenshots": False, "ui_text": False}):
        raise ValueError
    # Accept only the transport and cleanup combinations emitted by qa.run_job.
    transport = row.get("transport")
    if type(row.get("usb")) is not bool or "source" in row or "kind" in row:
        raise ValueError
    if row["platform"] == "ios":
        if row["cleanup_status"] != "PASS" or transport != ("shared-wda" if row["usb"] else None):
            raise ValueError
    elif transport not in (None, "wireless") or (transport and row["usb"]):
        raise ValueError
    events = row.get("events")
    if not isinstance(events, list) or not 1 <= step < len(events):
        raise ValueError
    if any(not isinstance(e, dict) or e.get("step") != i
           or e.get("result") not in ("TAPPED", "MATCHED", "ENTERED", "SCROLLED")
           for i, e in enumerate(events, 1)):
        raise ValueError
    tap, confirmation = events[step-1:step+1]
    if (set(tap) != {"step", "tap", "result"}
            or set(confirmation) != {"step", "expectTransition", "result", "tap_to_confirmation_ms"}
            or tap["result"] != "TAPPED" or confirmation["result"] != "MATCHED"):
        raise ValueError
    route = [{"tap": tap["tap"]}, {"expectTransition": confirmation["expectTransition"]}]
    validate({"persona": "Benchmark", "goal": "Confirm navigation", "steps": route})
    ms = confirmation["tap_to_confirmation_ms"]
    if type(ms) not in (int, float) or not math.isfinite(ms) or ms <= 0:
        raise ValueError
    conditions = [row[k] for k in FIELDS] + [row.get("transport"), row["usb"], route]
    return run, conditions, ms


def summarize(values):
    return {"n": len(values), "median_ms": statistics.median(values),
            "p95_ms": sorted(values)[math.ceil(len(values) * 0.95) - 1]}


def compare(before, after, step):
    if len(before) < 5 or len(before) != len(after):
        raise ValueError
    runs = set()
    reference = None
    results = {}
    for label, paths in (("before", before), ("after", after)):
        values = []
        for path in paths:
            run, conditions, ms = sample(path, step)
            if run in runs or (reference is not None and reference != conditions):
                raise ValueError
            reference = conditions
            runs.add(run)
            values.append(ms)
        results[label] = summarize(values)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=int, default=1, help="One-based tap index")
    for group in ("before", "after"):
        parser.add_argument("--" + group, type=Path, nargs="+", required=True)
    args = parser.parse_args(argv)
    try:
        result = compare(args.before, args.after, args.step)
    except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
        print("BLOCKED: supply equal groups of at least five unique successful, matched selector runs")
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
