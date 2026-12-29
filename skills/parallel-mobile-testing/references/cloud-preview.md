# From a browser preview to native iOS

Use this guide when a task involves an [iPhone or iPad preview in Codex Cloud](https://help.openai.com/en/articles/20001545-using-codex-cloud). Choose the workflow by where the app runs. An iPhone can display a browser preview or control a Mac running Xcode. Android and Apple Watch need their own test paths.

## Check a live preview

1. Identify the source revision and pending changes, or describe the standalone sample. Check SwiftUI dependencies, including data stores, environment objects and hardware integrations. Use synthetic data and document any stubs.
2. Open the private preview from the authorized cloud task. Try the agreed actions manually or with connected browser automation. The Python device runner does not drive this view.
3. For automation, inspect the current browser tree. Follow the preview panel through any nested frames to the app controls. Scope actions and assertions to the app so chat text cannot satisfy them. Use visible roles and labels. Rediscover frames after a reload instead of assuming a fixed depth, URL or screen position.
4. Verify the initial state, each transition and the final result in one uninterrupted session. For the Pine Ridge sample, open **View saved** and confirm **No saved trails**. Choose **Back**, **View trail**, then **Save trail**. Wait for **Trail saved**, open **View saved**, and confirm **Saved trails** contains exactly one **Pine Ridge** and no empty-state message.

## Handle loading and resets

The Pine Ridge check encountered loading delays and resets in **Phone** mode. **Full window** completed the flow. If the viewer stalls, check the rendered screen before acting. A control in the browser tree may still be behind a loading overlay. If available, switch to **Full window** and recheck the starting state. Restart the scenario only when the fixture is safe to repeat. Never combine steps across resets or repeat an uncertain write.

Record the mode, fixture, actions, expected and observed results, and any interruption. Keep an inconclusive Phone check separate from a successful Full window run. Distinguish your own checks from user or cloud agent reports. Leave inaccessible flows untested. Omit private links, credentials and personal data from shared evidence.

For preview-only requests, stop here. Leave simulator and hardware checks untested.

## Reproduce on a Mac

- Match the revision and any pending diff against the local checkout. A branch name alone cannot identify uncommitted edits. If changes are missing, report the mismatch before claiming to have tested the same code.
- Confirm the installed build comes from that source. Repeat the scenario with the same fixture and start state. Verify selectors against the native app. Use [WDA replay](setup.md) or a [reviewed XCUITest](apple.md). Follow the normal target and permission checks for hardware.
- Record the preview observation, simulator result and physical result separately. If behavior differs, describe both outcomes and any differences in data or dependencies. A browser observation cannot establish a native PASS or FAIL.

Keep notes in prose. Never feed a preview URL or observation to a device matrix, generate a synthetic native report from it or include it in evidence summaries. [Compare](compare.md) only reports from actual local replays.
