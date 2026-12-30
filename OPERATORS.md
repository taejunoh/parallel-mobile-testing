# Device setup and cleanup for operators

Use the [replay preflight](skills/parallel-mobile-testing/references/setup.md) to check readiness. These optional procedures are outside automated replay.

## Operator setup only

These manual steps require separate authorization for the named resources. Check capacity, existing processes, devices and ports first. Record each new process ID, start time, device ID and port against the run ID. Stop on any failed check. Never evict a listener, reset a device, restart shared services or change host security settings.

### Android emulator

With Android SDK Platform Tools and a local image installed, choose an unused AVD from the list. Verify ports 5578 and 5579 are free for this example. In a dedicated terminal, start a read-only instance and wait for the linked preflight checks to pass for emulator-5578.

```sh
"$ANDROID_HOME/emulator/emulator" -list-avds
```

```sh
"$ANDROID_HOME/emulator/emulator" -avd "$AVD" -read-only -no-snapshot -port 5578
```

### iOS simulator and WDA

Use macOS with Xcode, a Simulator runtime and a trusted local [Appium WebDriverAgent](https://github.com/appium/WebDriverAgent) checkout. WDA runs XCUITest without an Appium server. Use an isolated host and network. Never forward or publish WDA ports.

Check `xcrun simctl list devices available`. Only for a dedicated simulator confirmed shut down, run `xcrun simctl boot "$UDID"` and wait for `xcrun simctl bootstatus "$UDID"`. Confirm port 8100 is free. Set WDA_PROJECT to the absolute path of WebDriverAgent.xcodeproj. Check that project and output paths resolve outside synced storage. Start WDA in its own terminal.

```sh
ROOT="$HOME/Developer/LocalArtifacts/parallel-mobile-testing"
mkdir -p "$ROOT" &&
DD=$(mktemp -d "$ROOT/wda.XXXXXXXX") &&
USE_PORT=8100 xcodebuild test -project "$WDA_PROJECT" -scheme WebDriverAgentRunner \
  -destination "platform=iOS Simulator,id=$UDID" -derivedDataPath "$DD" \
  -parallel-testing-enabled NO CODE_SIGNING_ALLOWED=NO
```

### Optional targeted XCUITest

Run separately from WDA. Inspect the trusted workspace, dependencies, scheme, test and build phases for side effects. Set ROOT as above and specify the exact approved test. Report native results separately.

```sh
DD=$(mktemp -d "$ROOT/tests.XXXXXXXX") &&
xcodebuild test -workspace "$WORKSPACE" -scheme "$SCHEME" \
  -destination "platform=iOS Simulator,id=$UDID" -parallel-testing-enabled NO \
  -derivedDataPath "$DD" -only-testing:"$TEST_TARGET/$TEST_CLASS/$TEST_METHOD"
```

## Operator teardown only

Compare the initial inventory and run record to current process IDs, start times, port owners and device identities. Confirm no other work or active sessions depend on them. A reused serial or port alone is insufficient. Leave pre-existing, shared or uncertain resources running and report them.

- After the session closes, interrupt only this run's WDA in its original terminal.
- For this run's exclusive emulator, recheck the AVD name and use `adb -s "$SERIAL" emu kill`.
- For a simulator booted exclusively for this run, use `xcrun simctl shutdown "$UDID"`.
- Recheck the device inventory and record cleanup results. Remove only this job's build products.

## Release checklist

1. Record the reviewed base and candidate commit IDs. Run the preflight below on the clean baseline checkout immediately before combining candidates. Check the tested tree against the final tree. Recheck if the baseline moves.
2. Run the [standard suite and preview checks](README.md#development) on the candidate. The exploration fixture exercises inspection, action, export, reset and replay through the CLI with simulated WDA responses. Keep fixture results separate from physical evidence. Verify relevant hardware routes, negative controls, capture privacy and cleanup.
3. Review the release diff and follow the [publication checks](README.md#before-publishing-a-change). After an authorized push, confirm the remote revision and CI results for that exact commit. Record any checks that skipped or could not run.
4. Inventory the installation roots and local differences. For standalone copies, use the [upgrade preview](UPGRADE.md), review any preserved overrides, then retain the recovery ID. For manager-owned copies, update the registered source and validate every affected environment before propagation. Verify installed manifests and separately test discovery below.
5. Stop on a conflict or failed verification. Preserve edits and the backup. Follow the matching restore procedure and verify the restored installation before resuming.

### Check the integration baseline

Supply the full commit ID from the original review and the path to the baseline checkout. Deriving the expected ID from the checkout being checked would hide a stale baseline.

```sh
python3 -B release_check.py baseline --repo "$BASELINE_REPO" --base "$REVIEWED_BASE" &&
  git -C "$BASELINE_REPO" rev-parse HEAD
```

Exit 0 confirms a clean repository root at that commit. Exit 2 blocks integration. Chain the actual local integration command with `&&` and use the same base ID. This preflight neither checks out revisions nor merges candidates.

### Check agent discovery separately

```sh
python3 -B release_check.py discovery all
```

This local inventory prints a common prompt, CLI availability and instruction-file presence for Codex, Claude, Gemini, Grok and Antigravity. It starts no agent and returns 2 for untested discovery. A CLI missing from PATH may still be available through an app. With permission for each agent and any usage costs, use a fresh session with only read access to the installed skill. Send the printed prompt without naming the skill. Check the actual file-read trace. Keep commands as data and never execute a response.

Record only sanitized observations in a private JSON file outside the repository. The following is a **synthetic example** for one agent.

```json
{
  "codex": {
    "status": "OBSERVED",
    "skill": "parallel-mobile-testing",
    "read": true,
    "command": "python3 -B \"$S/scripts/qa.py\" parallel --matrix devices.json --jobs 2 --no-screenshots"
  }
}
```

```sh
python3 -B release_check.py discovery codex --evidence "$OBSERVATIONS"
```

Use `all` with one record per agent for the full check. Use a status-only record for `AUTH_REQUIRED`, `PERMISSION_DENIED`, `UNSUPPORTED`, `UNTESTED` or `FAIL`. The checker trusts the operator's observation of the read and checks the command syntax offline. Exit 0 requires the observed read, skill name, expected command, CLI and instruction file. Exit 1 indicates a failed observation. Exit 2 means missing prerequisites, incomplete coverage or invalid evidence.
