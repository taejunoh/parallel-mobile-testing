# Physical Apple Watch recovery evidence

Use a reviewed project adapter to record **one synthetic event per trial** on an approved physical pair. Run two separate trials, one for loss of radio connectivity and one for real background time. The checker only reads a trace. It cannot authenticate its origin, launch an app, change radios or observe a device. Keep the original observations for review. A passing fixture test never proves physical recovery. For simulated disconnects use [offline queue tests](offline.md).

Set `S` to the skill directory and `TRACE` to a local JSON trace under 8 MiB. Use a fresh output path under an existing non-synced parent.

```sh
BASE="$HOME/Developer/LocalArtifacts/parallel-mobile-testing"
mkdir -p "$BASE"
RUN=$(mktemp -d "$BASE/continuity.XXXXXXXX")
python3 -B "$S/scripts/continuity.py" --evidence "$TRACE" --out "$RUN/check"
```

The private `report.json` contains a verdict and reason without event IDs. Exit 0 means the recorded evidence passes. Exit 1 means contradictory outcomes such as early receipt or storage, a different ID, duplicate rows, a disappearing row, or no row ever saved with an empty query 35 seconds or more after the recovery delivery. Exit 2 means blocked or insufficient evidence, including missing deliveries or recovery without a contradicting row, malformed input or gaps in observation.

## Capture rules

- Record a single JSON object with `source="adapter"`, `physical=true`, `clock="monotonic_ms"`, `mode` (`radio` or `background`), synthetic `id` (1–128 ASCII letters, digits, dots, underscores or hyphens) and `created_ms`. Never label generated test data as a physical measurement.
- Align all times to one monotonic timeline in nonnegative integer milliseconds. Do not subtract raw clock readings from different devices. If alignment, link state or process state is uncertain, leave the trial blocked. Retain transitions as well as periodic observations. Gaps below the sampling limit can still hide transitions.
- Supply three strictly time-ordered arrays of pairs. Each `samples` entry is `[time_ms, state]`, each `deliveries` entry is `[receiver_time_ms, event_id]` including retries, and each `db` entry is `[time_ms, row_ids]` from an independent receiver database query. Include every row for this trial, preserving duplicate IDs. Never infer persisted rows from UI progress, acknowledgements or transport logs.
- Query the DB after event creation near the end of the waiting interval, then after recovery and again at least **35 seconds after the first saved observation**, covering the last delivery. Expect an empty list before recovery, then exactly one matching row throughout. A valid sequence might be `[[30000, []], [33500, ["qa-1"]], [68500, ["qa-1"]]]`. Keep the app and test data available through the last query.

## Radio outage

1. Obtain explicit approval before interrupting connectivity. Record original settings. Start with a connected pair and a loaded test card. Disable the Watch's active routes including Bluetooth, Wi-Fi and cellular if available. Record `radio_off_ms` when all are independently confirmed off by an operator or instrument. A reachability flag, red icon or pending count alone is insufficient.
2. Record `connected`, then consecutive `unreachable` samples spanning at least 25 seconds. Only then create the event while still unreachable. Keep sampling through creation and confirm it remains pending. Observe the empty DB within the last two seconds before restoring connectivity.
3. Restore the original settings even on failure. Record `radio_on_ms` when the first route is re-enabled, and end with a `connected` sample. Keep gaps at most two seconds including both boundaries. The off and on observations must bracket all unreachable samples. Any receiver delivery before restoration fails. Check the matching delivery, DB and final sender queue after recovery.

## Ten-minute background trial

1. In the foreground withhold the first receiver commit for the synthetic ID. Capture that delivery, then background the phone. Enable normal processing for recovery without injecting a new workout or event.
2. Record `foreground`, a continuous sequence of `background` or `suspended` observations spanning at least 600,000 ms, then `foreground`. Gaps including both boundaries must be at most 35 seconds. Use an external observer that does not foreground the app. A timer or a missing process alone cannot establish background time.
3. Confirm an empty DB in the final 35 seconds before return, a retry of the original ID on or after return, and the single saved row through the final query. Document any manual wake separately. A valid transport result does not prove unattended launch or UI automation.

Review pending queue clearance separately. The validator covers recorded receiver deliveries and DB snapshots. Remove only run-owned test resources after the checks.
