# Check a saved trail in Codex Cloud Preview

We used Chrome to open a private iOS preview from a Codex Cloud task. The task created a standalone SwiftUI sample with one synthetic trail and an in-memory saved flag. No repository was connected.

## Run the sample through Python

Use the [preview CLI](../skills/parallel-mobile-testing/references/cloud-preview.md#run-the-python-browser-check) on the Cloud computer serving the sample. The [ten-step plan](../skills/parallel-mobile-testing/references/preview-pine-ridge.json) uses exact English labels. For a negative control, make a separate copy and change the Pine Ridge count from 1 to 2. Run it against a fresh instance with `--timeout 3`. Expect exit 1 at step 9 with one observed match. Keep the original plan unchanged.

### Capture all four layouts

With `S`, `PORT` and the [Playwright encoder](../skills/parallel-mobile-testing/references/cloud-preview.md#record-a-preview) ready, run the same synthetic plan in four fresh sessions. Check each printed directory before sharing any footage.

```sh
for mode in "Full window" Phone Tablet Foldable; do
  python3 -B "$S/scripts/qa.py" preview --port "$PORT" \
    --mode "$mode" --plan "$S/references/preview-pine-ridge.json" \
    --record --step-delay 1500 || break
done
```

To check retention, use `--record-on-failure` alone with the original plan and then with the negative copy. Expect only `report.json` on success and an additional WebM and manifest for the count mismatch.

## Prepare a demo

1. Capture the real Cloud viewer with the commands above. Record the app build and runner revision alongside the private originals. Keep each mode’s report, manifest and WebM together outside Git.
2. In each run directory, compare `shasum -a 256 recording.webm` with `sha256` in `manifest.json`. Match the mode, plan digest and outcome to `report.json`. Decode the full clip with `ffmpeg -v error -xerror -i recording.webm -f null -`. Stop on a mismatch or decode error.
3. Watch each clip for the expected transitions and check for private URLs, account details or personal data. Recapture unsafe footage using synthetic data. Edit copies and disclose cuts, speed changes, overlays and separately recorded runs in the README.
4. Play both exports through the final frame. Replace only the reviewed `assets/demo.mp4` and `assets/demo.gif` in the repository. Update the README timing, captions and asset links, then follow the [development checks](../README.md#development).

## Repeat the browser check

Open the preview in **Full window**. Follow the [browser guide](../skills/parallel-mobile-testing/references/cloud-preview.md) to locate the app inside the preview panel. Scope every check to the app and keep the same session throughout.

| Action | Observed in the live run |
| --- | --- |
| Select **View saved** on the start screen | **No saved trails** |
| Select **Back** | **View trail** is available again |
| Select **View trail** | Pine Ridge details include **Save trail** |
| Select **Save trail** | **Trail saved** |
| Select **View saved** | **Saved trails** contains exactly one **Pine Ridge** |

The Python runner passed all ten steps in **Full window**, **Phone**, **Tablet** and **Foldable** and detected the deliberately wrong count. In a separate Chrome chat panel run, **Full window** completed the sequence but **Phone** had loading delays and resets. If the preview restarts, check the initial state again before repeating the disposable scenario. This sample does not test persistence.

## Check a compatible native app on a Mac

The [local replay plan](save-trail.json) starts at **View trail** and checks for the presence of **Pine Ridge**. The browser check also verified the initial empty state and counted the final matches. The recorded Outpost run uses a different app. Native testing of the cloud sample remains **Untested**.

1. For a repository project, identify the previewed commit and any uncommitted changes. For a standalone sample, compare the exported source with the local copy. Record any preview-only stubs or sample data. Verify that the installed test build includes the same changes. If you cannot establish that match, label the run as a separate check.
2. On an idle iOS simulator with WDA ready, start the English test build in the same fixture state. Review the plan against the app’s native accessibility labels. From the repository root, set the variables below to the verified simulator ID, bundle ID, WDA port, build and OS version.

```sh
python3 -B skills/parallel-mobile-testing/scripts/qa.py ios \
  --device "$UDID" --app "$BUNDLE_ID" --port "$WDA_PORT" \
  --build "$BUILD" --os-version "$OS_VERSION" \
  --no-screenshots --plan examples/save-trail.json
```

## Interpret the evidence

Keep the browser note separate from the native run’s local `report.json`. If only the final assertion fails, check whether the row is off screen or its accessibility label differs before diagnosing a save failure. A native PASS confirms that the expected labels appeared during this replay. Persistence after relaunch and physical iPhone behavior remain untested.
