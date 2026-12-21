"""Run selected XCUITests on an explicit iPhone, Apple Watch, or both."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
import uuid

from qa import exclusive, timestamp

PLATFORMS = {"phone": "iOS", "watch": "watchOS"}


def validate(flow, devices, physical):
    if not devices or len({v.lower() for v in devices.values()}) != len(devices):
        raise ValueError("Use distinct explicit destinations")
    pattern = (
        r"(?:[0-9a-f]{8}-[0-9a-f]{16}|[0-9a-f]{40})"
        if physical
        else (r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
    )
    if any(not re.fullmatch(pattern, v, re.I) for v in devices.values()):
        raise ValueError("Destination ID does not match selected mode")
    if not isinstance(flow, list) or not 1 <= len(flow) <= 32:
        raise ValueError("Expected 1 to 32 phases")
    for step in flow:
        if (
            not isinstance(step, list)
            or len(step) != 3
            or not all(isinstance(s, str) for s in step)
            or step[0] not in devices
            or not re.fullmatch(r"[\w][\w. -]{0,100}", step[1])
            or not re.fullmatch(r"[\w.-]+/[\w.]+/test\w+", step[2])
        ):
            raise ValueError(
                "Each phase needs a role, scheme and exact Target/Class/testMethod"
            )
    if set(devices) != {s[0] for s in flow}:
        raise ValueError("Supply exactly the devices used by this flow")


def output(*args):
    return json.loads(sp.check_output(["xcrun", *args], timeout=40, stderr=sp.DEVNULL))


def preflight(devices, physical, scratch):
    if physical:
        for role, uid in devices.items():
            for query in ("details", "lockState"):
                target = scratch / f"{role}-{query}.json"
                sp.run(
                    [
                        "xcrun",
                        "devicectl",
                        "device",
                        "info",
                        query,
                        "--device",
                        uid,
                        "--timeout",
                        "15",
                        "--json-output",
                        str(target),
                    ],
                    check=True,
                    timeout=25,
                    stdout=sp.DEVNULL,
                    stderr=sp.DEVNULL,
                )
                info = json.loads(target.read_text())["result"]
                if query == "lockState":
                    if info.get("passcodeRequired") is not False:
                        raise ValueError(f"Unlock the {role}")
                    continue
                hw, props = info["hardwareProperties"], info["deviceProperties"]
                if (
                    hw["udid"].lower() != uid.lower()
                    or hw["reality"] != "physical"
                    or hw["deviceType"]
                    != {"phone": "iPhone", "watch": "appleWatch"}[role]
                    or info["connectionProperties"]["pairingState"] != "paired"
                    or props.get("developerModeStatus") != "enabled"
                    or props.get("ddiServicesAvailable") is not True
                ):
                    raise ValueError(
                        f"Check {role} identity, pairing and developer services"
                    )
        return
    sims = output("simctl", "list", "devices", "booted", "-j")["devices"]
    for role, uid in devices.items():
        if not any(
            d["udid"].lower() == uid.lower()
            and d["state"] == "Booted"
            and d.get("isAvailable") is True
            and (".iPhone-" if role == "phone" else ".Apple-Watch-")
            in d["deviceTypeIdentifier"]
            for rows in sims.values()
            for d in rows
        ):
            raise ValueError(f"Expected a booted {role} simulator")
    if len(devices) == 2:
        pairs = output("simctl", "list", "pairs", "-j")["pairs"]
        if not any(
            pair["state"] == "(active, connected)"
            and all(pair[k]["udid"].lower() == v.lower() for k, v in devices.items())
            for pair in pairs.values()
        ):
            raise ValueError("An active connected simulator pair is required")


def verdict(summary, uid, code):
    rows = summary.get("devicesAndConfigurations", [])
    if len(rows) != 1 or rows[0]["device"]["deviceId"].lower() != uid.lower():
        return "BLOCKED"
    if summary.get("failedTests", 0) > 0:
        return "FAIL"
    if (
        code == 0
        and summary.get("result") == "Passed"
        and summary.get("passedTests") == 1
        and summary.get("skippedTests") == 0
        and summary.get("expectedFailures", 0) == 0
    ):
        return "PASS"
    return "BLOCKED"


def matched(tree, test):
    from urllib.parse import unquote

    pending = list(tree["testNodes"])
    cases = []
    while pending:
        node = pending.pop()
        if node.get("nodeType") == "Test Case":
            cases.append(node)
        pending.extend(node.get("children", []))
    return (
        len(cases) == 1
        and cases[0].get("result") == "Passed"
        and unquote(cases[0].get("nodeIdentifierURL", "")).endswith("/" + test)
    )


def execute(project, devices, physical, flow, folder, report):
    with ExitStack() as stack:
        for uid in sorted(devices.values()):
            stack.enter_context(exclusive(folder.parent, uid))
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=folder)))
        preflight(devices, physical, scratch)
        for idx, (role, scheme, test) in enumerate(flow, 1):
            uid = devices[role]
            bundle = folder / f"{idx:02}.xcresult"
            row = dict(
                role=role,
                scheme=scheme,
                test=test,
                started=timestamp(),
                status="BLOCKED",
            )
            report["phases"].append(row)
            platform = PLATFORMS[role] + ("" if physical else " Simulator")
            cmd = [
                "xcodebuild",
                "test",
                "-workspace" if project.suffix == ".xcworkspace" else "-project",
                str(project),
                "-scheme",
                scheme,
                "-destination",
                f"platform={platform},id={uid}",
                "-derivedDataPath",
                str(scratch / role),
                "-resultBundlePath",
                str(bundle),
                "-parallel-testing-enabled",
                "NO",
                "-disableAutomaticPackageResolution",
                "-skipPackageUpdates",
                "-only-testing:" + test,
                "PMT_RUN_ID=" + report["run"],
            ]
            with (folder / f"{idx:02}.log").open("xb") as log:
                code = sp.run(
                    cmd,
                    stdout=log,
                    stderr=sp.STDOUT,
                    timeout=600,
                    env=dict(os.environ, TMPDIR=str(scratch)),
                ).returncode
            if not bundle.exists():
                raise ValueError(
                    "Missing result bundle. Check build, signing and destination."
                )
            result = output(
                "xcresulttool", "get", "test-results", "summary", "--path", str(bundle)
            )
            row.update(
                status=verdict(result, uid, code),
                result=bundle.name,
                finished=timestamp(),
            )
            if row["status"] == "PASS":
                tree = output(
                    "xcresulttool",
                    "get",
                    "test-results",
                    "tests",
                    "--path",
                    str(bundle),
                )
                if not matched(tree, test):
                    row["status"] = "BLOCKED"
                    row["error"] = "Expected one matching UI test in the result bundle"
            print(idx, role, test, row["status"], flush=True)
            if row["status"] != "PASS":
                return row["status"]
    return "PASS"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--flow", required=True, type=Path)
    parser.add_argument("--watch")
    parser.add_argument("--phone")
    parser.add_argument(
        "--physical", action="store_true", help="Use authorized test hardware only"
    )
    args = parser.parse_args()
    os.umask(0o077)
    root = (Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing").resolve()
    project = args.project.resolve()
    if any(
        set(p.parts) & {"Documents", "Desktop", "Mobile Documents", "CloudStorage"}
        for p in (root, project)
    ):
        parser.error("Use a local non-synced project and artifact directory")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=root, prefix="apple-"))
    report = dict(
        run=uuid.uuid4().hex, physical=args.physical, phases=[], status="BLOCKED"
    )
    try:
        if not project.is_dir() or project.suffix not in {".xcodeproj", ".xcworkspace"}:
            raise ValueError("Expected a reviewed local Xcode project or workspace")
        flow = json.loads(args.flow.read_text())
        devices = {k: getattr(args, k) for k in PLATFORMS if getattr(args, k)}
        validate(flow, devices, args.physical)
        report["status"] = execute(
            project, devices, args.physical, flow, folder, report
        )
    except (
        OSError,
        sp.SubprocessError,
        KeyError,
        TypeError,
        ValueError,
        RuntimeError,
    ) as exc:
        report["error"] = (
            str(exc) if type(exc) in (ValueError, RuntimeError) else type(exc).__name__
        )
    (folder / "report.json").write_text(json.dumps(report, indent=2))
    print(report["status"], folder, report.get("error", ""))
    return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
