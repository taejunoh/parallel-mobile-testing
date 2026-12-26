"""Summarize local test reports without copying device IDs, paths or user data."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re

STATES = ("BLOCKED", "FAIL", "INSPECTED", "PASS")


def overall(states):
    return next((s for s in STATES if s in states), "BLOCKED")


def target(row):
    usb = row.get("usb", False)
    if type(usb) is not bool:
        raise ValueError
    if "transport" in row:
        if (row["platform"], row["transport"], usb) in (
            ("ios", "shared-wda", True), ("android", "wireless", False)
        ):
            return "physical"
        raise ValueError
    if row["platform"] == "ios" and not usb:
        return "simulator"
    if row["platform"] == "android":
        if re.fullmatch(r"emulator-[1-9][0-9]*", row["device"]):
            if not usb:
                return "emulator"
        elif usb:
            return "physical"
    raise ValueError


def summarize(data):
    if sum(k in data for k in ("kind", "phases", "runs", "platform")) != 1:
        raise ValueError
    status = data["status"]
    if data.get("kind") == "virtual":
        source = data["source"]
        if source not in ("adapter", "fixture"):
            raise ValueError
        env, rows = "virtual", data["cases"]
    elif data.get("kind") in ("mirror", "continuity"):
        if data.get("physical") is not True:
            raise ValueError
        rows, env = data["cases"], "physical"
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError
        if data["kind"] == "mirror":
            source = "mirror"
            if data["source"] != "wda" or (status == "PASS" and (
                rows[0].get("restored") is not True or rows[0].get("visual") != [8, 7, 6]
                or rows[0].get("cancel_visual") != 8 or rows[0].get("draft") != "cancelled"
                or rows[0].get("reason") != "cancel_verified"
            )):
                raise ValueError
        else:
            if data["source"] != "adapter" or data["mode"] not in ("radio", "background"):
                raise ValueError
            source = "trace-" + data["mode"]
            if status == "PASS" and rows[0].get("reason") != "verified_trace":
                raise ValueError
    elif data.get("doctor") is True:
        if data["physical"] is not True or data["phases"] != [] or status not in ("READY", "BLOCKED"):
            raise ValueError
        status = "INSPECTED" if status == "READY" else status
        source, env, rows = "doctor", "physical", [{"status": status}]
    elif "phases" in data:
        if type(data["physical"]) is not bool:
            raise ValueError
        source, rows = "apple", data["phases"]
        env = "physical" if data["physical"] else "simulator"
    elif "runs" in data:
        source, rows = "matrix", data["runs"]
        targets = {target(row) for row in rows}
        env = targets.pop() if len(targets) == 1 else "mixed"
    elif "platform" in data:
        source, env, rows = data["platform"], target(data), [data]
        if data.get("check_connection") is True:
            if (env != "physical" or "transport" not in data or data["events"] != []
                    or status not in ("READY", "BLOCKED")):
                raise ValueError
            source = "connection"
            status = "INSPECTED" if status == "READY" else status
            rows = [{"status": status}]
        if status == "PASS" and data["events"][-1]["result"] != "MATCHED":
            raise ValueError
    else:
        raise ValueError
    if not isinstance(rows, list):
        raise ValueError
    counts = Counter(row["status"] for row in rows)
    if not counts.keys() <= set(STATES) or status != overall(counts):
        raise ValueError
    return dict(source=source, environment=env, status=status, counts=dict(counts))


def read(path):
    try:
        if (
            not path.is_symlink()
            and path.is_file()
            and path.stat().st_size <= 8 * 1024 * 1024
        ):
            return summarize(json.loads(path.read_text(encoding="utf-8")))
    except (
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        RecursionError,
    ):
        pass
    return dict(source="unknown", environment="unknown", status="BLOCKED", counts={})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if set(args.out.resolve().parts) & {
        "Documents",
        "Desktop",
        "Mobile Documents",
        "CloudStorage",
    }:
        parser.error("Use a non-synced local directory")
    rows = [read(p) for p in args.reports]
    status = overall({r["status"] for r in rows})
    lines = [
        f"# Local evidence — {status}",
        "",
        "| Input | Source | Environment | Status | Pass | Fail | Blocked | Inspected |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i, row in enumerate(rows, 1):
        counts = [
            str(row["counts"].get(s, 0))
            for s in ("PASS", "FAIL", "BLOCKED", "INSPECTED")
        ]
        lines.append(
            f"| {i} | {row['source']} | {row['environment']} | {row['status']} | "
            + " | ".join(counts)
            + " |"
        )
    lines.extend(
        [
            "",
            "Counts refer to cases, Apple phases or device jobs in argument order.",
            "Virtual results do not establish device behavior. Unknown inputs require review.",
        ]
    )
    try:
        args.out.mkdir(mode=0o700)
        (args.out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        payload = dict(status=status, inputs=rows)
        (args.out / "report.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
    except OSError:
        parser.error("Use a new writable directory under a local artifact folder")
    print(status)
    return {"PASS": 0, "FAIL": 1}.get(status, 2)


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main())
