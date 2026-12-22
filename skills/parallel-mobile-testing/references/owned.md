# Install and remove one approved physical QA app

Use this opt-in helper only with permission to install and remove that specific development build. It can manage a standalone app or a prebuilt UI test runner on a paired, unlocked iPhone or Apple Watch. Use a separate receipt for each bundle and device. Keep the device exclusive to this run. Xcode and other tools can replace an app outside the skill's lock, and Apple’s uninstall command targets a bundle ID without an atomic installation check.

From the skill directory on macOS, set `PHONE_UDID` to the exact physical UDID and `QA_APP` to the absolute path of your local signed app. Substitute its actual bundle ID and CFBundleVersion below. Select `--target watch` with the Watch UDID for a Watch app and leave out `--min-free-mib`.

```bash
root="$HOME/Developer/LocalArtifacts/parallel-mobile-testing"
mkdir -p "$root"
run=$(mktemp -d "$root/owned.XXXXXXXX")
args=(--target phone --device "$PHONE_UDID" --bundle-id org.example.qa17.runner.xctrunner
      --build 19 --receipt "$run/runner.json")
python3 -B scripts/owned.py install "${args[@]}" --app "$QA_APP" --min-free-mib 512
```

Continue only after `INSTALLED`. When all device work is finished, use the same arguments and private receipt in the same shell.

```bash
python3 -B scripts/owned.py remove "${args[@]}"
```

- A phone install requires `--min-free-mib` (a positive number of MiB). Preflight blocks before installing if free space is below it or cannot be read with `ideviceinfo` from libimobiledevice over USB. A Watch install rejects the option because Watch free space cannot be measured. Removal has no storage gate.
- The app must declare `CFBundleSupportedPlatforms` as exactly `iPhoneOS` for a phone or `WatchOS` for a Watch. A phone app that embeds a Watch app is refused because removing it could also remove a Watch app that has no receipt.
- The receipt directory must already exist, be private to the current user (0700), and be outside synced storage. Keep it local. The 0600 receipt contains bundle and build details, a device digest and an installation-path digest.
- The ID must contain a dotted segment such as `qa`, `qa17`, `test`, `probe` or `uitests`. The plist, code signature and development entitlements must agree. An existing bundle or receipt blocks installation.
- The helper compares the installer’s app-container URL with a new device inventory. It refuses to claim apps installed indirectly by Xcode, Watch companion delivery or another process. A missing or changed identity blocks removal. It never uses a wildcard.
- Only `REMOVED` confirms a successful uninstall followed by an empty exact-ID query. Exit 2 or a pending receipt requires inspection. An interrupted install may have left an app. Preserve its receipt and report cleanup as unconfirmed. Never edit a receipt to claim ownership or retry blindly.
