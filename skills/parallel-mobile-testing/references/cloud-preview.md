# From a browser preview to native iOS

Use this guide when a task involves an [iPhone or iPad preview in Codex Cloud](https://help.openai.com/en/articles/20001545-using-codex-cloud). Choose the workflow by where the app runs. An iPhone can display a browser preview or control a Mac running Xcode. Android and Apple Watch need their own test paths.

## Run the Python browser check

Run on the **same computer as the SwiftUI viewer**, inside the authorized Cloud task. Confirm the app, current build, local HTTP port and disposable start state first. A port on your laptop points to your laptop. Never copy a private preview URL, browser profile or login tokens into a plan. The command does not build an app, start a listener or create a Cloud task.

Set `S` to the installed skill directory and `PORT` to the verified viewer port. Use Python 3.10+ with Playwright 1.51+ and its Chromium browser in a trusted environment. If they are missing, use the [setup instructions](#optional-browser-setup). Review the [Pine Ridge plan](preview-pine-ridge.json) and adapt it to your own fixture.

```sh
python3 -B "$S/scripts/qa.py" preview --port "$PORT" \
  --mode "Full window" --plan "$S/references/preview-pine-ridge.json"
```

The runner opens a fresh headless browser on loopback. It selects the viewer mode, scopes controls to the app frame and stops at the first failure. Use `--channel chrome` for an installed Google Chrome. The default per-operation timeout is 15 seconds. Set `--timeout` to 1–60 seconds. Use `--mode Phone`, `Tablet` or `Foldable` only when supported by the viewer. Modes are browser layouts.

Each plan contains only a `steps` array with 1–100 actions. End with an assertion. Use exact, nonblank labels of up to 160 characters.

| Step | Behavior |
| --- | --- |
| `{"tap":"Save trail"}` | Click one button by accessible name. Ambiguous or inaccessible targets block the run. |
| `{"expect":"Trail saved"}` | Wait for one visible exact text match. |
| `{"count":{"text":"Pine Ridge","equals":1}}` | Wait for the given number of visible exact matches (0–1000). |

Pair a zero count with a positive destination check first. An absent label alone cannot prove navigation. Use trusted synthetic fixtures only. Review the effect of each tap and avoid accounts, payments and destructive controls.

Read the printed directory’s `report.json`. A `cloud-preview` report contains a plan digest, mode, step outcomes and assertion counts. It omits labels, URLs and screenshots. Exit 0 means the preview plan passed. Exit 1 indicates an assertion mismatch. Exit 2 indicates a blocked run, including unavailable dependencies or a detected frame reset. Invalid plans stop before report creation. Never submit preview reports to native comparison or evidence tools.

### Record a preview

Recording is off by default. Confirm permission to capture the entire viewer and use synthetic data. Both recording options write video to disk during the run. Visible text can include sensitive information even when the JSON report omits it. Review recordings before sharing and keep them out of Git.

Install the Playwright encoder in the same environment if needed, including when using system Chrome.

```sh
python3 -m playwright install ffmpeg
python3 -B "$S/scripts/qa.py" preview --port "$PORT" \
  --plan "$S/references/preview-pine-ridge.json" --mode Phone \
  --record --step-delay 1500
```

| Option | Effect |
| --- | --- |
| `--record` | Keep the main viewer video for every run that produces one. |
| `--record-on-failure` | Keep available video on FAIL or BLOCKED. Delete temporary footage on PASS. Choose only one recording flag. |
| `--step-delay MS` | Wait 0–10000 milliseconds before each tap, even without video. Default 0. Assertions still use their own timeout. |

For a completed replay, recording holds the final screen for at least 500 ms or the requested delay, whichever is longer. A missing encoder blocks recording. A run blocked before capture starts may have no video. If interrupted abruptly, check the private run directory for unfinished files.

Follow `video` and `manifest` in `report.json` to find `recording.webm` (1100 × 940 browser viewport) and `manifest.json`. The manifest lists the file size in bytes, SHA-256, plan digest, mode, delay and outcome. Verify the hash before editing the video. Use the report for assertion results.

### Optional browser setup

In a dedicated virtual environment outside synchronized directories, install only if necessary and permitted by the task. Skip the browser download when using an installed Chrome.

```sh
python3 -m pip install 'playwright>=1.51,<2'
python3 -m playwright install chromium
```

## Check a live preview through chat

1. Identify the source revision and pending changes, or describe the standalone sample. Check SwiftUI dependencies, including data stores, environment objects and hardware integrations. Use synthetic data and document any stubs.
2. Open the private preview from the authorized cloud task. Try the agreed actions manually or with connected browser automation. This path uses the signed-in browser. Record it as a separate check.
3. For automation, inspect the current browser tree. Follow the preview panel through any nested frames to the app controls. Scope actions and assertions to the app so chat text cannot satisfy them. Use visible roles and labels. Rediscover frames after a reload instead of assuming a fixed depth, URL or screen position.
4. Verify the initial state, each transition and the final result in one uninterrupted session. For the Pine Ridge sample, open **View saved** and confirm **No saved trails**. Choose **Back**, **View trail**, then **Save trail**. Wait for **Trail saved**, open **View saved**, and confirm **Saved trails** contains exactly one **Pine Ridge** and no empty-state message.

## Handle loading and resets

In the ChatGPT panel, **Phone** had loading delays and resets while **Full window** completed the Pine Ridge flow. The separate loopback CLI completed both modes as well as **Tablet** and **Foldable**. If the viewer stalls, check the rendered screen before acting. A control in the browser tree may still be behind a loading overlay. If available, switch to **Full window** and recheck the starting state. Restart the scenario only when the fixture is safe to repeat. Never combine steps across resets or repeat an uncertain write.

Record the mode, fixture, actions, expected and observed results, and any interruption. Distinguish the browser panel from the CLI even when both use the same screen mode. Distinguish your own checks from user or cloud agent reports. Leave inaccessible flows untested. Omit private links, credentials and personal data from shared evidence.

For preview-only requests, stop here. Leave simulator and hardware checks untested.

## Reproduce on a Mac

- Match the revision and any pending diff against the local checkout. A branch name alone cannot identify uncommitted edits. If changes are missing, report the mismatch before claiming to have tested the same code.
- Confirm the installed build comes from that source. Repeat the scenario with the same fixture and start state. Verify selectors against the native app. Use [WDA replay](setup.md) or a [reviewed XCUITest](apple.md). Follow the normal target and permission checks for hardware.
- Record the preview observation, simulator result and physical result separately. If behavior differs, describe both outcomes and any differences in data or dependencies. A browser observation cannot establish a native PASS or FAIL.

Keep manual notes in prose. Never feed a preview URL or observation to a device matrix, generate a synthetic native report from it or include it in evidence summaries. [Compare](compare.md) only reports from actual local replays.
