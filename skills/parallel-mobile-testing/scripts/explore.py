"""One interactive device lease. Commands are JSON lines, never executable UI text."""
from collections import Counter
import json
import secrets
import sys

from assertions_ui import replay, validate


def emit(data):
    print(json.dumps(data), flush=True)


def inspect(nodes, query, show_text, prefix):
    if query is not True:
        validate(dict(persona="Guest", goal="Inspect", steps=[{"expect": query}]))
    counts = Counter((k, n.get(k)) for n in nodes for k in ("id", "label"))
    refs, rows = {}, []
    for index, node in enumerate(nodes):
        row = {k: node[k] for k in ("type", "enabled", "selected", "x", "y") if k in node}
        if show_text:
            row.update({k: node[k] for k in ("id", "label") if node.get(k)})
        if query is not True and not query.items() <= node.items():
            continue
        # Only export observed strings when discovery was explicitly enabled.
        keys = ("id", "label") if show_text and query is True else (() if query is True else query)
        for key in keys:
            value = node.get(key)
            if isinstance(value, str) and value.strip() and counts[key, value] == 1:
                ref = f"{prefix}-{index + 1}"
                refs[ref] = ({key: value}, node)
                row["ref"] = ref
                break
        rows.append(row)
    emit({"nodes": rows})
    return refs


def explore(driver, job, report, folder, private):
    plan = dict(persona="Explorer", goal="Replay reviewed exploration", timeoutSeconds=30, steps=[])
    steps = plan["steps"]
    refs = {}
    session = secrets.token_hex(6)
    report["explore"] = True
    emit({"ready": True})
    for index, line in enumerate(sys.stdin, 1):
        if index > 150 or len(line) > 16384:
            raise ValueError("Exploration limit exceeded")
        command = json.loads(line)
        if not isinstance(command, dict) or len(command) != 1:
            raise ValueError("Send one command per line")
        op, query = next(iter(command.items()))
        if op == "inspect":
            refs = inspect(driver.visible_nodes(), query, job.get("include_ui_text"),
                           f"{session}-{index}")
            continue
        if op == "export" and query is True:
            validate(plan, job["platform"])
            if any("input" in s for s in steps) and not job.get("include_plan_text"):
                raise ValueError("Export with synthetic input requires --include-plan-text")
            (folder / "plan.json").write_text(json.dumps(plan, indent=2))
            return "PASS"
        if op == "quit" and query is True:
            return "INSPECTED"
        if op in ("expectChanged", "expectTransition"):
            raise ValueError("Change assertions need a pre-reviewed plan")
        if len(steps) >= 50:
            raise ValueError("At most 50 steps")
        binding = None
        target = query.get("target", query) if isinstance(query, dict) else query
        if isinstance(target, dict) and set(target) == {"ref"}:
            ref = target["ref"]
            if not isinstance(ref, str) or ref not in refs:
                raise ValueError("Unknown or expired reference")
            selector, original = refs[ref]
            binding = (selector, original)
            if target is query:
                command = {op: selector}
            else:
                query["target"] = selector
        refs = {}
        step = dict(plan, steps=[command])
        validate(step, job["platform"], partial=True)
        if op == "input":
            private.append(query["text"])
        status = replay(driver, step, folder, report["events"], binding=binding,
                        no_screenshots=True)
        if status != "PASS":
            return status
        steps.append(command)
        emit({"step": len(steps), "result": report["events"][-1]["result"]})
    raise RuntimeError("Exploration interrupted before export or quit")
