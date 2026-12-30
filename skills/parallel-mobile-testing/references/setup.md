# Local test setup

## Agent preflight and replay

For explicitly reserved virtual targets that need boot, use [managed lifecycle](lifecycle.md). For default replay, use only an already running, authorized, idle emulator or simulator and its ready local driver. Record the run ID, initial device state, selected device ID and driver port. If a prerequisite is missing, ownership is unclear or the device is busy, report BLOCKED and leave it alone. A test request alone does not authorize provisioning, restarting or stopping services.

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

## Physical reconnection

Use the previously authorized target from trusted host or project settings. Keep device IDs, addresses, broker URLs and pairing codes private. If the target is ambiguous, resolve its identity before connecting. Use one single-device command per target. Matrix files cannot opt into these transports. For a normal run, replace `--check-connection` with `--app "$APP_ID" --no-screenshots` and optionally `--plan "$PLAN"`. Each run checks the connection before opening the app. A connection check issues no UI actions and READY verifies only the connection.

### USB iPhone with shared WDA

Use this mode only on a host configured with the single-device `~/.local/bin/wda-shared` broker. Its resolved executable has sibling `device` and `state` files. For the approved broker phone, read its configured UDID locally without printing it.

```sh
~/.local/bin/wda-shared status
UDID="$(cat "$(dirname "$(realpath ~/.local/bin/wda-shared)")/device")"
python3 -B "$S/scripts/qa.py" ios --shared-wda --device "$UDID" --check-connection
```

The CLI validates the selected phone and invokes `wda-shared run` once around the entire job. Do not nest wrappers. The broker reuses or starts its USB runner under an exclusive lock. The child verifies the loopback listener and preserves the complete WDA_URL path prefix. Only an idle, ready WDA may open a session. Close only that session. Leave the broker running.

If busy, wait for the owner and retry preflight. Never launch a parallel WDA or iproxy. If readiness fails, check USB presence and broker status again. Request only necessary cable, unlock or trust actions after recovery fails. Do not restart another session.

### Wireless Android

Use an existing local ADB server and the approved hardware serial (ro.serialno). Use trusted configuration or a known device record to resolve it. Never substitute an IP address, emulator ID or the first discovered phone.

```sh
python3 -B "$S/scripts/qa.py" android --wireless --device "$SERIAL" --check-connection
```

1. Reuse a matching online transport from `adb devices -l`. Otherwise find the serial-specific `_adb-tls-connect._tcp` service via `adb mdns services`. Ignore pairing advertisements. An already connected 127.0.0.1 tunnel can be reused with a verified serial and a known endpoint. Never create or dial a loopback tunnel.
2. Connect once to the discovered private LAN IPv4 address and port. If discovery misses, use the trusted `PMT_ANDROID_LAST_ADDRESS` override or the last verified numeric endpoint cached per serial under `~/Developer/LocalArtifacts/parallel-mobile-testing/wireless`. The override is for this invocation only. Never scan ports or disconnect other devices.
3. Recheck the device list, transport ID, serial and physical device properties. Stop on ambiguity or identity mismatch. Commands stay pinned to the verified transport. A lost connection during execution requires a fresh preflight and review of the last action.
4. Only after automatic recovery fails, ask for wireless debugging status or the current connection address as needed. Request pairing information only if pairing is absent or authorization is confirmed invalid. A changed port or failed discovery alone does not establish this. Never record pairing codes.

## USB Android

Use only an explicitly approved, unlocked, dedicated USB test device with an existing local ADB server. Confirm a unique authorized `device` row with USB and transport metadata in `adb devices -l`. Never enable debugging, accept trust prompts or switch transports on the user's behalf. If your host omits USB metadata, stop. For an already paired wireless device, use the separate procedure above.

```sh
python3 -B "$S/scripts/qa.py" android --usb --no-screenshots --device "$SERIAL" --app "$PACKAGE" --plan "$PLAN"
```

For parallel replay, set `"usb": true` on each USB Android row and pass `--usb` on the parallel command. The driver pins the connection by transport ID. Review every plan before replay. Use synthetic data, keep identifiers private and avoid system apps. Hardware execution is **Untested**.

### Wait for an occupied hardware lease

Add `--wait-ready 30` to a single physical device command to wait up to 30 seconds for the shared iPhone broker lease or the selected Android device's local runner lock. The range is 0–300 whole seconds. Zero is the default and fails immediately on contention. The budget covers lock waiting only. Connection setup and driver calls have separate timeouts.

Only a busy lock is polled. The broker can still refuse a competing acquisition. The runner checks the connection and observes the UI afresh before the first action. An Android lock only covers cooperating local jobs. Confirm external device use separately. A connection error, lost foreground or interrupted action stops the run. Review the last report, restore a known start and begin a new inspection when safe. No action is automatically repeated.
