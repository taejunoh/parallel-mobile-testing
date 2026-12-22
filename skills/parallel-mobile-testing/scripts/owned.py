"""Manage a single explicitly approved QA app on a physical Apple device."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import stat
import subprocess as sp
import tempfile

from apple import validate_devices
from apple_health import Preflight, physical_preflight
from qa import exclusive

ROOT = (Path.home() / "Developer/LocalArtifacts/parallel-mobile-testing").resolve()


def require(condition):
    if not condition:
        raise ValueError("Ownership check failed")


def verify_app(app, bundle, build, target):
    require(app.is_absolute() and app.suffix == ".app" and not app.is_symlink())
    info = plistlib.loads((app / "Info.plist").read_bytes())
    require(info["CFBundlePackageType"] == "APPL" and info["CFBundleIdentifier"] == bundle
            and info["CFBundleVersion"] == build)
    require(not any((app / name).exists() for name in ("Watch", "com.apple.WatchPlaceholder")))
    platform = {"phone": "iPhoneOS", "watch": "WatchOS"}[target]
    require(info.get("CFBundleSupportedPlatforms") == [platform])
    sp.run(["/usr/bin/codesign", "--verify", "--strict", "--deep", str(app)],
           timeout=60, capture_output=True, check=True)
    signed = sp.run(["/usr/bin/codesign", "-d", "--xml", "--entitlements", "-", str(app)],
                    timeout=15, capture_output=True, check=True)
    entitlements = plistlib.loads(signed.stdout)
    require(entitlements.get("get-task-allow") is True and re.fullmatch(
        r"[A-Z0-9]{10}\." + re.escape(bundle), entitlements["application-identifier"]))


def control(uid, *args):
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / "result.json"
        sp.run(["xcrun", "devicectl", "device", *args, "--device", uid,
                "--timeout", "90", "--json-output", str(output)],
               check=True, timeout=105, capture_output=True)
        data = json.loads(output.read_text())
        require(data["info"]["outcome"] == "success")
        return data.get("result")


def lookup(uid, bundle):
    apps = control(uid, "info", "apps", "--include-default-apps", "--include-app-clips",
                   "--include-removable-apps", "--include-container-paths", "--bundle-id", bundle)["apps"]
    require(isinstance(apps, list) and len(apps) <= 1)
    if not apps:
        return None
    require(apps[0]["bundleIdentifier"] == bundle)
    return apps[0]


def fingerprint(url):
    # Both spellings point at the same iOS app container.
    match = re.fullmatch(r"file://(?:/private)?/var/containers/Bundle/Application/"
                         r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}/"
                         r"[^/?#]+\.app)/?", url)
    require(match)
    return hashlib.sha256(match[1].encode()).hexdigest()


def installed_id(uid, bundle, build):
    app = lookup(uid, bundle)
    require(app and app["builtByDeveloper"] is True and app["bundleVersion"] == build)
    return fingerprint(app["url"])


def write_receipt(handle, record):
    handle.seek(0)
    json.dump(record, handle)
    handle.truncate()
    handle.flush()
    os.fsync(handle.fileno())


def manage(args):
    uid, bundle, build, path = args.device, args.bundle_id, args.build, args.receipt
    devices = {args.target: uid}
    validate_devices(devices, True)
    require(re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", bundle)
            and re.search(r"\.(?:qa|test|probe|uitests)[0-9]*(?:\.|$)", bundle, re.I)
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", build))
    folder = path.parent
    require(path.is_absolute() and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077)
    base = dict(schema=1, target=args.target, device=hashlib.sha256(uid.lower().encode()).hexdigest(),
                bundle=bundle, build=build, baseline="absent")
    install = args.action == "install"
    for location in [ROOT, folder, *([args.app] if install else [])]:
        require(not set(location.resolve().parts) & {"Desktop", "Documents", "Mobile Documents", "CloudStorage"})
    minimum_mib = None
    if install:
        # Free space can only be measured on a phone.
        minimum_mib = args.min_free_mib
        require(minimum_mib is None if args.target == "watch"
                else type(minimum_mib) is int and minimum_mib >= 1)
        verify_app(args.app, bundle, build, args.target)
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with exclusive(ROOT, uid), tempfile.TemporaryDirectory() as scratch:
        physical_preflight(devices, Path(scratch), {}, minimum_mib)
        if install:
            require(lookup(uid, bundle) is None)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
            with os.fdopen(os.open(path, flags, 0o600), "w") as handle:
                write_receipt(handle, dict(base, state="pending"))
                apps = control(uid, "install", "app", str(args.app))["installedApplications"]
                require(isinstance(apps, list) and len(apps) == 1 and apps[0]["bundleID"] == bundle)
                identity = fingerprint(apps[0]["installationURL"])
                require(identity == installed_id(uid, bundle, build))
                write_receipt(handle, dict(base, state="installed", identity=identity))
        else:
            with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK), "r+") as handle:
                st = os.fstat(handle.fileno())
                require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1
                        and st.st_uid == os.getuid() and not st.st_mode & 0o077)
                record = json.load(handle)
                require(record == dict(base, state="installed", identity=record["identity"]))
                require(record["identity"] == installed_id(uid, bundle, build))
                control(uid, "uninstall", "app", bundle)
                require(lookup(uid, bundle) is None)
                write_receipt(handle, dict(record, state="removed"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("install", "remove"):
        command = actions.add_parser(action)
        command.add_argument("--target", choices=("phone", "watch"), required=True)
        command.add_argument("--device", required=True)
        command.add_argument("--bundle-id", required=True)
        command.add_argument("--build", required=True)
        command.add_argument("--receipt", type=Path, required=True)
        if action == "install":
            command.add_argument("--app", type=Path, required=True)
            command.add_argument("--min-free-mib", type=int,
                                 help="Required free MiB on the iPhone, phone target only")
    args = parser.parse_args()
    if args.action == "install" and (
        (args.min_free_mib is None) != (args.target == "watch")
        or args.min_free_mib is not None and args.min_free_mib < 1
    ):
        parser.error("--min-free-mib is required (positive) for phone and not accepted for watch")
    os.umask(0o077)
    try:
        manage(args)
    except Preflight as exc:
        parser.exit(2, f"BLOCKED. {exc}\n")
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError,
            sp.SubprocessError, plistlib.InvalidFileException, KeyboardInterrupt):
        parser.exit(2, "BLOCKED. Inspect local receipt and device state before retrying.\n")
    print("INSTALLED" if args.action == "install" else "REMOVED")


if __name__ == "__main__":
    main()
