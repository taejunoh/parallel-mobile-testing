# Local test setup

## Agent preflight and replay

Use only an already running, authorized, idle emulator or simulator and its ready local driver. Record the run ID, initial device state, selected device ID and driver port. If a prerequisite is missing, ownership is unclear or the device is busy, report BLOCKED and leave it alone. A test request alone does not authorize provisioning, restarting or stopping services.

Use synthetic data and a disposable fixture. Activation may resume an old screen. Verify the start state and keep the same device throughout the plan. The optional Settings examples below require explicit scope for Settings and the English top-level screen. Set S to the installed skill directory.

### Android

With a running local ADB server, check `adb devices -l`. Set SERIAL to the approved emulator serial. Verify its AVD name, state `device` and boot property `1` before replay. The image needs UI Automator and a launchable activity. Exclude USB and network targets.

```sh
adb -s "$SERIAL" emu avd name
adb -s "$SERIAL" shell getprop sys.boot_completed
```

```sh
python3 -B "$S/scripts/qa.py" android --device "$SERIAL" --app com.android.settings --plan "$S/references/android-settings.json"
```

### iOS

Set UDID to the approved simulator UUID. Confirm it is booted and the dedicated WebDriverAgent (WDA) listener is ready with a null sessionId. This example uses port 8100. The runner checks the loopback listener against SIMULATOR_UDID. Never take over another session.

```sh
xcrun simctl list devices booted
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8100/status
```

```sh
python3 -B "$S/scripts/qa.py" ios --device "$UDID" --app com.apple.Preferences --plan "$S/references/ios-settings.json"
```

## Operator setup only

These manual steps require separate authorization for the named resources. Check capacity, existing processes, devices and ports first. Record each new process ID, start time, device ID and port against the run ID. Stop on any failed check. Never evict a listener, reset a device, restart shared services or change host security settings.

### Android emulator

With Android SDK Platform Tools and a local image installed, choose an unused AVD from the list. Verify ports 5578 and 5579 are free for this example. In a dedicated terminal, start a read-only instance and wait for the preflight checks above to pass for emulator-5578.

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
