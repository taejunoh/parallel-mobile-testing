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
