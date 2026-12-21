# PairProbe

This disposable SwiftUI fixture verifies a round trip through WatchConnectivity. It uses no accounts, HealthKit data or backend. Both apps replace their own latest application context, so use dedicated test bundle IDs on an approved pair.

Copy this folder to an unsynced local directory. With XcodeGen installed, run `xcodegen generate` there. For hardware, replace `PROBE_ID` in `project.yml` with a unique test bundle ID, regenerate, and configure signing for both apps and both UI test targets. Use the same project and bundle IDs throughout a run. Check Xcode recognizes the pair before running.

From the generated project directory, set S to the installed skill folder and PHONE and WATCH to the UDIDs of a booted, connected simulator pair. The bundled [flow](flow.json) selects all five tests.

```sh
python3 -B "$S/scripts/apple.py" --project PairProbe.xcodeproj --flow flow.json --phone "$PHONE" --watch "$WATCH"
```

Run these UI tests in order with **one fresh** `PMT_RUN_ID` build setting per round trip. The value must be the same for all five phases. Each UI test reads it from its test bundle and passes it to the app at launch. Rebuild for every new run.

| Scheme | Test identifier | Observation |
| --- | --- | --- |
| PhoneProbe | `PhoneProbeUITests/PhoneFlow/testReady` | Phone app launches and shows Send |
| WatchProbe | `WatchProbeUITests/WatchFlow/testReady` | Watch app activates and shows Waiting |
| PhoneProbe | `PhoneProbeUITests/PhoneFlow/testSend` | Phone queues the request |
| WatchProbe | `WatchProbeUITests/WatchFlow/testReceiveAndReply` | Watch receives the matching request and queues its reply |
| PhoneProbe | `PhoneProbeUITests/PhoneFlow/testVerifyReply` | Phone receives the matching reply |

Only the last check establishes the round trip after the preceding phases pass. The apps use the latest received application context across relaunches. A queued update alone does not establish delivery. The system schedules delivery, so a timeout can indicate a connectivity or timing problem. Do not reuse an old run ID or run multiple flows on the same pair concurrently.
