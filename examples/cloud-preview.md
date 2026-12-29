# Reproduce a missing saved trail on iPhone

This is a hypothetical walkthrough. It assumes you have a compatible app and a synthetic Pine Ridge fixture. The [replay plan](save-trail.json) contains only the steps. See the [Cloud Preview guide](../skills/parallel-mobile-testing/references/cloud-preview.md) for scope and limitations.

## Browser observation

Start as a weekend hiker with Pine Ridge visible and no saved trails. Tap **View trail**, then **Save trail**. Suppose **Trail saved** appears, but after you tap **View saved**, the **Saved trails** screen is empty. You expected to see **Pine Ridge**. Record the discrepancy as a preview observation. Native iOS remains **Untested**.

## Reproduce on a Mac

1. Identify the previewed commit and any uncommitted changes. Record any preview-only stubs or sample data. Verify that the installed test build includes the same changes. If you cannot establish that match, label the run as a separate check.
2. On an idle iOS simulator with WDA ready, start the English test build in the same fixture state. Review the plan against the app’s native accessibility labels. From the repository root, set the variables below to the verified simulator ID, bundle ID, WDA port, build and OS version.

```sh
python3 -B skills/parallel-mobile-testing/scripts/qa.py ios \
  --device "$UDID" --app "$BUNDLE_ID" --port "$WDA_PORT" \
  --build "$BUILD" --os-version "$OS_VERSION" \
  --no-screenshots --plan examples/save-trail.json
```

## Interpret the evidence

Keep the browser note separate from the native run’s local `report.json`. If only the final assertion fails, check whether the row is off screen or its accessibility label differs before diagnosing a save failure. A native PASS confirms that the expected labels appeared during this replay. Persistence after relaunch and physical iPhone behavior remain untested.
