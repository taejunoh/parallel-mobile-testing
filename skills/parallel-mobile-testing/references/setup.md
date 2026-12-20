# Local test setup

## Agent preflight and replay

Use only an already running, authorized, idle emulator or simulator and its ready local driver. Record the run ID, initial device state, selected device ID and driver port. If a prerequisite is missing, ownership is unclear or the device is busy, report BLOCKED and leave it alone. A test request alone does not authorize provisioning, restarting or stopping services.

Use synthetic data and a disposable fixture. Activation may resume an old screen. Verify the start state and keep the same device throughout the plan. The optional Settings examples below require explicit scope for Settings and the English top-level screen. Set S to the installed skill directory.

### Android

Use an existing local IPv4 loopback TCP ADB server with a matching client version. The runner checks the listener before device commands. Have the operator confirm the server is ready before you check `adb devices -l`. Set SERIAL to the approved emulator serial. Verify its AVD name, state `device` and boot property `1` before replay. The image needs UI Automator and a launchable activity. Exclude USB and network targets.

```sh
adb -s "$SERIAL" emu avd name
adb -s "$SERIAL" shell getprop sys.boot_completed
```

```sh
python3 -B "$S/scripts/qa.py" android --device "$SERIAL" --app com.android.settings --no-screenshots --plan "$S/references/android-settings.json"
```

### iOS

Set UDID to the approved simulator UUID. Confirm it is booted and the dedicated WebDriverAgent (WDA) listener is ready with a null sessionId. This example uses port 8100. The runner checks the loopback listener against SIMULATOR_UDID. Never take over another session.

```sh
xcrun simctl list devices booted
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:8100/status
```

```sh
python3 -B "$S/scripts/qa.py" ios --device "$UDID" --app com.apple.Preferences --no-screenshots --plan "$S/references/ios-settings.json"
```
