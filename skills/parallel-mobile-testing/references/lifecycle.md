# Reserved virtual devices

Use `--manage-virtual` only for existing, dedicated simulator or AVD targets the operator has reserved for this run. First inspect the existing device list. Prefer an idle running target. Coordinate with anyone using the same account, app state, WDA or machine before booting a device. The runner's local locks cover cooperating jobs only. Without the flag, the operator retains lifecycle control.

```sh
python3 -B "$S/scripts/qa.py" ios --manage-virtual --device "$UDID" --port "$PORT" --app "$BUNDLE_ID" --plan "$PLAN" --no-screenshots
python3 -B "$S/scripts/qa.py" android --manage-virtual --device "$SERIAL" --avd "$AVD" --app "$PACKAGE" --plan "$PLAN" --no-screenshots
```

For a matrix, pass the flag to `parallel` and supply an `avd` name in each Android row. Hardware transports are excluded. Choose explicit targets with the test app installed and local data paths outside synced folders. Never use an account or target that another task may need during the run.

- iOS requires an available iOS simulator and a dedicated WDA listener configured to become ready after boot. The runner uses simctl, waits for boot, then checks the listener and idle session. It does not install or launch WDA. A newly booted simulator can shut down only after the original listener still passes its PID and session checks.
- Android requires a ready local ADB server, `emulator` and `lsof` on PATH. Use an exact AVD name and an emulator serial with an even console port from 5554 through 5682. A matching live instance is reused. A different port already serving the AVD blocks startup. A new headless, read-only process runs without snapshots. Cleanup checks the AVD, foreground app and child console ownership before terminating only that child. Allow up to ten seconds for ADB to drop the transport. A persistent or reused serial leaves cleanup unconfirmed without another stop attempt.

Check the run ID and `lifecycle` in each report. `PRESERVED` leaves an existing target running. `STOPPED` confirms cleanup of a target started here. `UNCONFIRMED` means to check the target before reuse. Record any interrupted run without a final report as unverified. If readiness, ownership or driver cleanup is uncertain, inspect the device and coordinate with its owner. Never erase or automatically retry a partially executed plan.
