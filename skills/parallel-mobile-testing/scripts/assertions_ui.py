"""Exact visible assertions. Observed UI text is compared only in memory by default."""
import json
import re
import time


ACTIONS = {"tap", "input", "scroll", "scrollUntilVisible"}
STATES = {"expectEnabled": "enabled", "expectSelected": "selected"}
ASSERTIONS = {"expect", "expectAbsent", "expectCount", "expectTransition", "expectChanged", *STATES}


def _selector(value):
    if not isinstance(value, dict) or len(value) != 1:
        raise ValueError("Provide a single selector")
    key, text = next(iter(value.items()))
    if key not in ("id", "label") or not isinstance(text, str) or not text.strip():
        raise ValueError("Select an exact, nonempty label or id")


def validate(plan, platform=None, *, partial=False):
    required = {"persona", "goal", "steps"}
    if (not isinstance(plan, dict) or not required <= plan.keys()
            or plan.keys() - required - {"timeoutSeconds", "stableSamples"}):
        raise ValueError("Expected persona, goal and steps with optional wait settings")
    for key in ("persona", "goal"):
        if not isinstance(plan[key], str) or not plan[key].strip():
            raise ValueError("Persona and goal must be nonempty text")
    for key, limit in (("timeoutSeconds", 60), ("stableSamples", 5)):
        if key in plan and (type(plan[key]) is not int or not 1 <= plan[key] <= limit):
            raise ValueError(f"{key} must be an integer from 1 to {limit}")
    steps = plan["steps"]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 50:
        raise ValueError("Provide 1 to 50 steps per scenario")
    has_action = False
    for step in steps:
        if not isinstance(step, dict) or len(step) != 1:
            raise ValueError("Provide one operation per step")
        op, query = next(iter(step.items()))
        if op in ("expectChanged", "expectTransition") and not has_action:
            raise ValueError("A change needs a preceding action")
        if op in ACTIONS:
            has_action = True
        if op == "scroll":
            if query not in ("down", "up"):
                raise ValueError("Scroll down or up")
        elif op == "scrollUntilVisible":
            if (not isinstance(query, dict) or set(query) != {"target", "direction", "maxScrolls"}
                    or query["direction"] not in ("down", "up")
                    or type(query["maxScrolls"]) is not int or not 1 <= query["maxScrolls"] <= 10):
                raise ValueError("Specify a target, direction up or down, and maxScrolls from 1 to 10")
            _selector(query["target"])
        elif op == "input":
            if not isinstance(query, dict) or set(query) != {"target", "text"}:
                raise ValueError("Input needs target and text")
            text = query["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 128 or not text.isprintable():
                raise ValueError("Use 1-128 printable characters of synthetic text")
            if platform == "android" and not re.fullmatch("[a-zA-Z0-9 ]+", text):
                raise ValueError("Android accepts ASCII letters, digits and spaces")
            _selector(query["target"])
        elif op == "expectCount":
            if (not isinstance(query, dict) or set(query) != {"target", "count"}
                    or type(query["count"]) is not int or query["count"] < 0):
                raise ValueError("Expected a target and a nonnegative integer count")
            _selector(query["target"])
        elif op == "expectTransition":
            if not isinstance(query, dict) or set(query) != {"from", "to"} or query["from"] == query["to"]:
                raise ValueError("Specify distinct from and to selectors")
            _selector(query["from"])
            _selector(query["to"])
        elif op == "expectChanged":
            if (not isinstance(query, dict) or set(query) != {"target", "field"}
                    or query["field"] not in ("label", "value")):
                raise ValueError("Specify a target and a label or value field")
            _selector(query["target"])
            if (("id" not in query["target"] and query["field"] != "value")
                    or (platform == "android" and query["field"] == "value")):
                raise ValueError("Use a stable id and an available field. Android exposes label.")
        elif op in STATES and isinstance(query, dict) and "target" in query:
            if set(query) != {"target", "value"} or type(query["value"]) is not bool:
                raise ValueError("Specify a target and a boolean value")
            _selector(query["target"])
        elif op in ("expect", "tap", "expectAbsent", *STATES):
            _selector(query)
        else:
            raise ValueError("Unknown operation")
    if not partial and not ASSERTIONS.intersection(steps[-1]):
        raise ValueError("Finish with a visible expectation")


def capture(driver, folder, index, include_ui_text=False, no_screenshots=False):
    if no_screenshots:
        nodes = driver.visible_nodes()
    else:
        png, nodes = driver.snapshot()
        (folder / f"{index:02}.png").write_bytes(png)
    evidence = nodes if include_ui_text else [
        {k: n[k] for k in ("x", "y") if type(n.get(k)) is int}
        for n in nodes
    ]
    (folder / f"{index:02}.json").write_text(json.dumps(evidence, indent=2))
    return nodes


def _hits(nodes, selector):
    field, value = next(iter(selector.items()))
    return [node for node in nodes if node.get(field) == value]


def _field(nodes, query):
    matches = _hits(nodes, query["target"])
    if query["field"] == "value":
        matches = [node for node in matches if "value" in node]
    if len(matches) != 1 or not isinstance(matches[0].get(query["field"]), str):
        raise RuntimeError("Change assertion requires one target with a readable field")
    return matches[0][query["field"]]


def _check_baseline(nodes, following):
    """Check every assertion tied to this action before sending a gesture."""
    for step in following:
        op, query = next(iter(step.items()))
        if op in ACTIONS:
            return
        if op == "expectTransition":
            if not _hits(nodes, query["from"]) or _hits(nodes, query["to"]):
                raise RuntimeError("Transition needs the source alone before the action")
        if op == "expectChanged":
            _field(nodes, query)


def _match(driver, op, query, before, nodes):
    """Return (satisfied, stability key). Never persist the stability key."""
    if op == "expectTransition":
        return not _hits(nodes, query["from"]) and bool(_hits(nodes, query["to"])), None
    if op == "expectChanged":
        old = _field(before, query)
        if not _hits(nodes, query["target"]):
            return False, None
        current = _field(nodes, query)
        return current != old, current
    if op == "expectCount":
        return len(_hits(nodes, query["target"])) == query["count"], None
    if op in ("input", "scroll", "scrollUntilVisible"):
        # Wait for the actual input field. The driver rechecks writability before typing.
        targets = _hits(nodes, query["target"]) if op == "input" else nodes
        if op == "input" and any("value" in n for n in targets):
            # The iOS driver exposes value only for nonsecure native input fields.
            targets = [n for n in targets if "value" in n]
        if op == "input" and len(targets) > 1:
            raise RuntimeError("Ambiguous input target")
        return bool(targets), [(n.get("id"), n.get("label"), n.get("x"), n.get("y")) for n in targets]
    expected = True
    if op in STATES and "target" in query:
        query, expected = query["target"], query["value"]
    hits = _hits(nodes, query)
    if op in ("tap", *STATES) and hits:
        if len(hits) != 1:
            raise RuntimeError("Ambiguous target. Use a unique selector.")
        node = hits[0]
        if op == "tap":
            if node.get("enabled") is False:
                raise RuntimeError("Disabled tap target")
            return True, node
        state = node.get(STATES[op])
        if op == "expectSelected" and "selected" not in node and hasattr(type(driver), "is_selected"):
            state = driver.is_selected(query, node)
        return state is expected, (node.get("id"), node.get("x"), node.get("y"))
    if op in STATES:
        return False, None
    return (not hits if op == "expectAbsent" else bool(hits)), None


def _observe(driver, folder, index, op, query, before, timeout, samples, include_ui_text, no_screenshots, binding=None):
    deadline = time.monotonic() + timeout
    # A negative observation during loading is especially prone to false passes.
    needs_stability = op in ASSERTIONS - {"expect"} or (op in ACTIONS and before is not None)
    required = samples or (2 if needs_stability and timeout else 1)
    consecutive, previous = 0, None
    while True:
        nodes = capture(driver, folder, index, include_ui_text, no_screenshots)
        if binding is not None:
            selector, original = binding
            if _hits(nodes, selector) != [original]:
                raise RuntimeError("Stale reference. Inspect again.")
        readable = any(n.get("label") or n.get("id") for n in nodes)
        matched, key = _match(driver, op, query, before, nodes) if readable else (False, None)
        consecutive = (consecutive + 1 if key == previous else 1) if matched else 0
        previous = key
        if consecutive >= required:
            return nodes, key
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if not readable:
                raise RuntimeError("No readable nodes. Check the driver and foreground app.")
            if op in ASSERTIONS:
                return None, None
            raise RuntimeError("Action target missing or unstable. Inspect the last capture.")
        time.sleep(min(0.25, remaining))


def replay(driver, plan, folder, events, wait=6, *, include_ui_text=False, no_screenshots=False, binding=None):
    if plan is None:
        capture(driver, folder, 0, include_ui_text, no_screenshots)
        return "INSPECTED"
    before = None
    tap_start = None
    timeout = plan.get("timeoutSeconds", wait)
    for offset, step in enumerate(plan["steps"]):
        index = len(events) + 1
        op, query = next(iter(step.items()))
        event = {"step": index, **step, "result": "BLOCKED"}
        if op == "input":
            event["input"] = {"target": query["target"]}
        events.append(event)
        nodes, key = _observe(driver, folder, index, op, query, before, timeout,
                              plan.get("stableSamples"), include_ui_text, no_screenshots, binding)
        if nodes is None:
            event["result"] = "FAIL"
            return "FAIL"
        if tap_start is not None and op == "expectTransition":
            event["tap_to_confirmation_ms"] = (time.monotonic_ns() - tap_start) / 1_000_000
        tap_start = None
        if op in ACTIONS:
            _check_baseline(nodes, plan["steps"][offset + 1:])
            before = nodes
        if op == "tap":
            tap_start = time.monotonic_ns()
            if hasattr(type(driver), "tap_selector"):
                driver.tap_selector(query, key)
            else:
                driver.tap(key["x"], key["y"])
            event["result"] = "TAPPED"
        elif op == "input":
            field, value = next(iter(query["target"].items()))
            if binding is None:
                driver.enter_text(field, value, query["text"])
            else:
                driver.enter_text(field, value, query["text"], observed=binding[1])
            event["result"] = "ENTERED"
        elif op == "scrollUntilVisible":
            event["scrolls"] = 0
            while not _hits(nodes, query["target"]):
                if event["scrolls"] >= query["maxScrolls"]:
                    event["result"] = "FAIL"
                    return "FAIL"
                driver.scroll(query["direction"])
                event["scrolls"] += 1
                nodes, _ = _observe(driver, folder, index, op, query, before, timeout,
                                    plan.get("stableSamples"), include_ui_text, no_screenshots)
            event["result"] = "MATCHED"
        elif op == "scroll":
            driver.scroll(query)
            event["result"] = "SCROLLED"
        else:
            event["result"] = "MATCHED"
    return "PASS"
