"""Compare two local UI replay reports without following links or printing identifiers."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

FIELDS = ("platform", "app", "device_key", "os_version", "plan_digest", "build")
STATUSES = ("PASS", "FAIL", "BLOCKED", "READY", "INSPECTED")


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("status") not in STATUSES:
        raise ValueError
    rows = data.get("runs", [data])
    if not isinstance(rows, list) or not rows or ("runs" in data and "platform" in data):
        raise ValueError
    links = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("platform") not in ("ios", "android"):
            raise ValueError
        if row.get("status") not in STATUSES or row.get("test_status", "BLOCKED") not in STATUSES:
            raise ValueError
        if "runs" in data:
            # Only use the embedded summary, never open a path supplied by a report.
            link = row.get("report")
            if (not isinstance(link, str) or link in links or
                    not re.fullmatch(r"[0-9]{2,}-" + row["platform"] + r"/report\.json", link)):
                raise ValueError
            links.add(link)
        elif "report" in row:
            raise ValueError
        for key in FIELDS:
            if row.get(key) is not None and not isinstance(row[key], str):
                raise ValueError
    if "runs" in data:
        states = {r["status"] for r in rows}
        if not states <= {"PASS", "FAIL", "BLOCKED"}:
            raise ValueError
        if data["status"] != next(s for s in ("BLOCKED", "FAIL", "PASS") if s in states):
            raise ValueError
    return rows


def known(row, key):
    value = row.get(key) or ""
    if key in ("device_key", "plan_digest"):
        return bool(re.fullmatch(r"[0-9a-f]{64}", value))
    return value.strip().lower() not in ("", "unknown", "n/a", "unspecified", "redacted")


def classify(before, after):
    missing = [k for k in FIELDS if not (known(before, k) and known(after, k))]
    changed = [k for k in FIELDS if k not in missing and before[k] != after[k]]
    old, new = (r.get("test_status", r["status"]) for r in (before, after))
    if any(r["status"] not in ("PASS", "FAIL") or r["status"] != r.get("test_status")
           or r.get("cleanup_status") not in ("PASS", "NOT_NEEDED") for r in (before, after)):
        label = "BLOCKED"
    elif missing:
        label = "INSUFFICIENT_METADATA"
    elif set(changed) - {"build"}:
        label = "CONDITIONS_CHANGED"
    elif old == new:
        label = "STABLE"
    else:
        label = "REGRESSION" if new == "FAIL" else "IMPROVED"
    return dict(result=label, before=old, after=new, changed=changed, missing=missing)


def compare(previous, latest):
    left, right = (dict(enumerate(rows, 1)) for rows in (previous, latest))
    pairs = []
    # Serialized matrices may run different scenarios on the same device.
    for keys in (("platform", "app", "device_key", "plan_digest"),
                 ("platform", "app", "device_key"), ("platform", "app")):
        indexes = []
        for rows in (left, right):
            index = {}
            for i, row in rows.items():
                if all(known(row, k) for k in keys):
                    index.setdefault(tuple(row[k] for k in keys), []).append(i)
            indexes.append(index)
        for key, ids in indexes[0].items():
            other = indexes[1].get(key, [])
            if len(ids) == len(other) == 1:
                i, j = ids[0], other[0]
                pairs.append(dict(previous=i, latest=j, **classify(left.pop(i), right.pop(j))))
    if len(previous) == len(latest) == 1 and left:
        pairs.append(dict(previous=1, latest=1, **classify(left.pop(1), right.pop(1))))
    for side, rows in (("previous", left), ("latest", right)):
        pairs.extend({side: i, "result": "UNMATCHED"} for i in rows)
    counts = Counter(pair["result"] for pair in pairs)
    return dict(counts=counts, comparisons=pairs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("latest", type=Path)
    args = parser.parse_args(argv)
    try:
        result = compare(read(args.previous), read(args.latest))
    except (OSError, ValueError, RecursionError):
        print(json.dumps({"error": "Invalid or unavailable UI replay report"}))
        return 2
    print(json.dumps(result, indent=2))
    labels = set(result["counts"])
    if labels - {"REGRESSION", "IMPROVED", "STABLE"}:
        return 2
    return int("REGRESSION" in labels)


if __name__ == "__main__":
    raise SystemExit(main())
