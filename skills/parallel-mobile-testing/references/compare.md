# Compare two UI replays

Keep [Cloud Preview observations](cloud-preview.md) outside this comparison. Never invent a device, OS or build for a browser session. If a bug first appeared in preview, collect native replays before and after the fix to check for a regression.

Use a previous and a latest local `qa.py` report for the same reviewed scenario. Pass each job's verified app build and OS version during collection with `--build` and `--os-version`, or `build` and `os_version` strings in the matrix. These are operator declarations. Check them against the installed app and device before comparing. Verify the same account, fixture and starting state. For an unmanaged Android emulator, verify the AVD independently because a port can be reused by a different image.

```sh
python3 -B "$S/scripts/compare.py" "$PREVIOUS/report.json" "$LATEST/report.json"
```

This command reads the two reports offline and prints JSON. It never opens a child link or a saved plan. Matrix rows use one-based indices in each input. Pairing first uses platform, app, device key and plan digest. Remaining pairs can match by unique device within an app or unique app within a platform to flag plan and device changes. Review unmatched rows individually. No identifiers, raw input or metadata values appear in the output.

- `REGRESSION` means PASS became FAIL. `IMPROVED` means FAIL became PASS. `STABLE` includes repeated failures, so always check `before` and `after`.
- `changed` lists differing fields. A build change is expected when checking a fix. A different platform, app, device key, OS version or plan digest gives `CONDITIONS_CHANGED`. Missing comparison fields give `INSUFFICIENT_METADATA`.
- `BLOCKED` covers incomplete tests, older reports without separate result and cleanup states, and cleanup failures. A comparison cannot establish the cause of a result change.

Exit 0 means every pair was comparable and none regressed. Exit 1 means at least one regression among fully comparable pairs. Exit 2 means invalid input or at least one inconclusive pair. Check the counts for regressions even on exit 2.

## Measure tap-to-confirmation latency

A replayed `tap` immediately followed by a successful `expectTransition` records `tap_to_confirmation_ms` on the assertion event. Timing starts at the runner's call to the driver, after the initial selector wait and baseline check. It includes foreground checks, native element resolution, the tap, polling, local evidence writes and stable confirmation. This measures the complete interaction cost seen by the runner. It does not isolate application rendering time. Interactive steps have no shared timing window.

Use a reviewed, reversible route. Start from the same screen, restore it after each run and alternate the driver versions. Record verified `--build` and `--os-version` values, use `--no-screenshots` and leave UI text capture off. Keep the device, app, transport, build, plan, OS, driver environment and load fixed except for the code being measured. Decide the acceptable slowdown before collecting results. Stop if an action, confirmation or cleanup fails. Never loop through an uncertain tap.

```sh
python3 -B "$S/scripts/latency.py" --step 1 \
  --before "$BEFORE"/*/report.json --after "$AFTER"/*/report.json
```

Use the one-based tap step. Each group needs at least five distinct successful single-device replay reports with the same conditions and equal sample counts. Use trusted reports, keep simulations separate and verify the runner revision independently. The summary prints the median and nearest-rank p95 in milliseconds. With fewer than 20 observations the p95 is the largest sample. Exit 2 means invalid or incomparable evidence. A valid comparison alone establishes no performance target.
