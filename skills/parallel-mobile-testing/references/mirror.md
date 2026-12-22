# Reversible Watch editor check

This narrow fallback uses Apple Watch Mirroring through a dedicated iPhone WebDriverAgent session. Use it after assessing [direct developer access](apple.md). It does not repair the Watch developer tunnel. A Mac pairing entry cannot establish which Watch the iPhone is wearing or controlling. Confirm the active pair, an unlocked Watch, exclusive access, and permission to temporarily enable mirroring and discard a synthetic draft. Never turn off wrist detection, change passcodes or change radio settings for this check.

## Calibration

Use only a reviewed, isolated development app with a unique QA icon and a disposable editor. The initial profile targets English, portrait 440 × 956 points, standard display settings and the layout below. The profile supplies exact labels, never coordinates or commands. The QA app must be configured to avoid saving edits until confirmation. A different control layout requires a reviewed code change and fresh tests. Do not use on arbitrary third-party screens.

Save this example as a private local JSON file and substitute the actual synthetic fixture labels, phone companion ID and build.

```json
{
  "bundle": "org.example.qa1",
  "build": "1",
  "icon": "QA Probe",
  "title": "Sample item",
  "set": "Set 1 / 3",
  "button": "20, kg, × 8 reps"
}
```

The Watch editor must expose Reps, Weight, Close and a Finish set label. The left side of Reps must decrement exactly once. The inner Close must cancel. The expected state is 8 → 7 → 6 → cancel → 8 on the same card. The driver reopens the editor once after cancelling to read that 8 on screen, then cancels again. Check the Watch build separately before starting. The driver checks the phone build and Watch icon. It cannot read the Watch build through mirroring.

## Run

1. On the approved iPhone open Settings → Accessibility → Apple Watch Mirroring. The switch must be off. Leave any pre-existing session untouched. Supply the dedicated WDA session ID privately via `PMT_WDA_SESSION`. The driver uses the phone's local developer tunnel on port 8100. It never starts or deletes WDA sessions.
2. Set S to the absolute skill path, PHONE and WATCH to the approved physical UDIDs, and PROFILE to the reviewed file. Use macOS with Xcode, Swift and Vision.

```sh
python3 -B "$S/scripts/mirror.py" --physical --phone "$PHONE" --watch "$WATCH" \
  --profile "$PROFILE" --allow-mirroring
```

Agents must give this command a timeout of at least 10 minutes. A shorter limit can kill it before mirroring is restored.

3. Review the printed directory's report.json. A run checks that Vision works before its first tap, then the Settings switch, foreground app, layout and session before interacting. It tries the Digital Crown at most twice and taps only the unique QA icon, once it has stopped moving. If the QA icon opens a recognizable interrupted editor, it cancels that disposable draft once and verifies the expected card. It never taps Finish set. Vision checks the expected full line at each step even when the accessibility tree still reports 8. An OCR retry reads another frame without repeating a decrement. Images and OCR text stay in memory.
4. On exit, including Ctrl-C, SIGTERM and SIGHUP, the driver spends about 30 seconds closing only the mirror it opened and verifying the switch stays off. Only SIGKILL, power loss or a lost connection can cut this step off. `restored` covers the mirroring switch only. If it is false (CHECK MIRRORING), inspect Settings manually before continuing. `restore_error` holds the restore failure, while `reason` keeps the original one.
5. `draft` covers the Watch edit: `none` if the driver found and opened no editor, `cancelled` after the visual check, otherwise `unconfirmed` (CHECK WATCH EDIT). An unconfirmed run may leave an unsaved QA edit. Re-enter only after confirming ownership. Never infer a Watch-side save, real radio recovery, or unattended availability from this result.
