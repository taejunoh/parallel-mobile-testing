# From a browser preview to native iOS

Use this guide when a task involves an [iPhone or iPad preview in Codex Cloud](https://help.openai.com/en/articles/20001545-using-codex-cloud). Choose the workflow by where the app runs. An iPhone can display a browser preview or control a Mac running Xcode. Android and Apple Watch need their own test paths.

## Check one screen

1. In the existing cloud task, identify the source revision, pending changes, screen and expected behavior. Check whether the screen can start with synthetic data. For SwiftUI, inspect environment objects, data stores, package dependencies and any UIKit or hardware integrations the interaction needs.
2. Ask Codex to show the screen in a preview. If a dependency prevents rendering, record the blocker. If a fixture or stub is used, name it and limit conclusions to what it exercises. A preview that cannot load gives no verdict on the native app.
3. Try the agreed steps with disposable data. Record the starting state, actions, expected result and what actually appeared. Distinguish direct observations from user reports. If the preview is inaccessible, mark it untested. Keep private links, credentials and personal data out of notes.

For a preview-only request, stop here. Leave simulator and hardware results untested. Do not start WDA, boot a device or create a cloud job to fill the gap.

## Reproduce on a Mac

- Match the revision and any pending diff against the local checkout. A branch name alone cannot identify uncommitted edits. If changes are missing, report the mismatch before claiming to have tested the same code.
- Confirm the installed build comes from that source. Repeat the scenario with the same fixture and start state. Verify selectors against the native app. Use [WDA replay](setup.md) or a [reviewed XCUITest](apple.md). Follow the normal target and permission checks for hardware.
- Record the preview observation, simulator result and physical result separately. If behavior differs, describe both outcomes and any differences in data or dependencies. A browser observation cannot establish a native PASS or FAIL.

Keep notes in prose. Never feed a preview URL or observation to a device matrix, generate a synthetic native report from it or include it in evidence summaries. [Compare](compare.md) only reports from actual local replays.
