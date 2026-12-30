<h1 align="center">parallel-mobile-testing</h1>

<p align="center"><strong>Test and record SwiftUI in four Codex Cloud Preview modes with Python and Playwright.</strong><br>
Pine Ridge passed all 10 steps in Full window, Phone, Tablet and Foldable.<br>
Replay iOS and Android flows in parallel and verify iPhone–Watch handoffs.</p>

<p align="center">
  <a href="#install"><img src="assets/install.svg" alt="Install" height="40"></a>
  <a href="#demo"><img src="assets/watch.svg" alt="Watch demo" height="40"></a>
  <a href="skills/parallel-mobile-testing/references/setup.md"><img src="assets/guide.svg" alt="Documentation" height="40"></a>
</p>

<p align="center">
  <a href="https://github.com/taejunoh/parallel-mobile-testing/actions/workflows/tests.yml"><img src="https://github.com/taejunoh/parallel-mobile-testing/actions/workflows/tests.yml/badge.svg?branch=main" alt="Tests on main"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-556177" alt="MIT license"></a>
  <a href="#install"><img src="https://img.shields.io/badge/python-3.10%2B-326893" alt="Python 3.10+"></a>
  <a href="#run-in-parallel"><img src="assets/replay.svg" alt="iOS and Android local replay"></a>
  <a href="#what-passed-in-pine-ridge"><img src="assets/preview.svg?v=four-modes" alt="Codex Cloud Preview — Pine Ridge passed in 4 of 4 modes"></a>
  <a href="https://repofinch.com/repos/taejunoh/parallel-mobile-testing"><img src="https://img.shields.io/badge/RepoFinch-b43e0d" alt="RepoFinch"></a>
  <a href="https://skills.sh/taejunoh/parallel-mobile-testing/parallel-mobile-testing"><img src="https://img.shields.io/badge/Skills.sh-383c49" alt="Skills.sh"></a>
</p>

<p align="center"><a href="#from-codex-cloud-preview-to-an-ios-test">Preview guide</a> · <a href="#agent-support">Compare agent support</a> · <a href="#run-in-parallel">Run in parallel</a> · <a href="#read-the-results">Read results</a></p>

<a id="demo"></a>

![Four recorded SwiftUI previews show Pine Ridge moving from an empty list to one saved trail. A separate check catches an incorrect count before the local iOS and Android replay.](assets/demo.gif?v=live-replay)

[Download the 45-second recording (MP4, 1080p)](https://github.com/taejunoh/parallel-mobile-testing/raw/refs/heads/main/assets/demo.mp4?v=live-replay) · [Preview plan](skills/parallel-mobile-testing/references/preview-pine-ridge.json) · [Local plan](examples/save-trail.json) · [Run the example](examples/cloud-preview.md)

**0–5 s** — The Python command appears beside the live Pine Ridge app in Codex Cloud Preview.

**5–25 s** — Watch Full window, Phone, Tablet and Foldable side by side. Playwright recorded four separate runs of the same SwiftUI build. We trimmed loading time, slowed playback and aligned the recordings for comparison.

**25–35 s** — Each mode passed all 10 steps. In a fifth run, we deliberately expected two entries. The app showed one. The runner stopped at step 9 with exit code 1. The labels and counts come from the [run reports](#what-passed-in-pine-ridge).

**35–45 s** — An earlier recording shows Outpost, a separate offline app, running on iOS and Android at 2× playback speed. Tap indicators and results are overlays. The last iOS frame is a screenshot from that run.

## iPhone and Apple Watch

![Paired simulators send a request, reply from the watch and verify delivery on the phone.](assets/watch-pair.gif)

[Watch the 12-second recording](assets/watch-pair.mp4) · [Try PairProbe](examples/watch-pair/README.md) · [Native test guide](skills/parallel-mobile-testing/references/apple.md)

Five XCUITests check a WatchConnectivity round trip on paired iOS 26.5 and watchOS 26.5 simulators. Each run uses a new ID. The final assertion requires the matching reply. The video crops the recorded app screens, adds captions and trims waiting time.

### Physical Watch checks

Start with a dedicated, approved pair. These checks answer different questions. Whether Xcode reaches the Watch is separate from whether the app delivers its data.

| Question | Local tool | Evidence |
| --- | --- | --- |
| Can Xcode reach each device? | [Apple doctor](skills/parallel-mobile-testing/references/apple.md#diagnose-a-physical-destination-before-installation) | Pairing, developer mode, tunnel, developer services, unlock state and nested connection errors |
| Is there room for the next install? | [Phone storage](skills/parallel-mobile-testing/references/apple.md#diagnose-a-physical-destination-before-installation) | Immediate free bytes against a chosen threshold, using ideviceinfo |
| Can the editor be reached through the phone? | [Mirroring](skills/parallel-mobile-testing/references/mirror.md) | Dedicated WDA session, matching companion build, calibrated screen and unique Watch icon |
| Can an interrupted edit be discarded safely? | [Editor recovery](skills/parallel-mobile-testing/references/mirror.md#run) | Recognized synthetic draft, cancellation, original card and mirroring switch restored |
| Does the visible value change? | [Local Vision](skills/parallel-mobile-testing/scripts/ReadMirror.swift) | Full-line checks for 8 → 7 → 6, then 8 again after cancelling, even with stale accessibility labels |
| Did the event survive a real outage? | [Radio trace](skills/parallel-mobile-testing/references/continuity.md#radio-outage) | 25 seconds unreachable before creation, empty receiver DB, matching ID and one settled row |
| Did the phone spend ten minutes in the background? | [Background trace](skills/parallel-mobile-testing/references/continuity.md#ten-minute-background-trial) | Timed state observations, retry after foreground return and a second DB check at least 35 seconds after storage |
| Can the test installation be removed? | [Ownership receipts](skills/parallel-mobile-testing/references/owned.md) | Absent baseline, signed QA build, matching installation identity and verified absence after explicit removal |

From this checkout, set PHONE and WATCH to the authorized hardware UDIDs. Adjust the example free-space threshold to the build.

```sh
S="$PWD/skills/parallel-mobile-testing"
python3 -B "$S/scripts/apple.py" --physical --doctor --phone "$PHONE" --watch "$WATCH" --min-free-mib 512
```

The doctor is read-only. READY appears as INSPECTED in combined reports. Mirroring is an opt-in English 440 × 956 editor check with a prepared Settings screen. Trace checks require a reviewed recording adapter and do not switch radios. Report manual wakes and operator actions separately. **Untested on hardware** for these packaged commands. Local coverage includes simulated device responses, synthetic timelines and macOS Vision checks. Linux CI skips the Vision tests.

## Run without devices

Check retry and storage behavior in seconds with Python 3.10+ on macOS or Linux. From this checkout, run the following in a local, non-synced workspace.

```sh
S="$PWD/skills/parallel-mobile-testing"
RUN=$(mktemp -d)
python3 -B "$S/scripts/offline.py" --out "$RUN/queue"
python3 -B "$S/scripts/evidence.py" "$RUN/queue/report.json" --out "$RUN/summary"
cat "$RUN/summary/report.md"
```

The default runs eight cases against a disposable SQLite fixture. It simulates 15-second, 1-minute, 10-minute and 30-minute outages, with and without process restarts. A delayed delivery and lost receipt force a duplicate send. The receiver must save the correct value exactly once and the sender must stop retrying after acknowledgement.

[Connect your own queue](skills/parallel-mobile-testing/references/offline.md) with a reviewed local Python adapter. Add `--repeat 3` for unattended runs. Reports keep virtual results separate from simulator and hardware results. Only a dedicated device test can check physical disconnection and OS background behavior.

## From Codex Cloud Preview to an iOS test

Run `qa.py preview` **inside the Cloud task hosting the running SwiftUI app**. Use a Python environment with [Playwright and Chromium](skills/parallel-mobile-testing/references/cloud-preview.md#optional-browser-setup). From this checkout, set `PORT` to the viewer’s local HTTP port and review the [sample plan](skills/parallel-mobile-testing/references/preview-pine-ridge.json).

```sh
S="$PWD/skills/parallel-mobile-testing"
python3 -B "$S/scripts/qa.py" preview --port "$PORT" \
  --mode "Full window" --plan "$S/references/preview-pine-ridge.json"
```

The runner opens an isolated browser and checks exact button names, visible text and counts. It writes a separate `cloud-preview` report. If you only have the private link, use the [connected browser workflow](skills/parallel-mobile-testing/references/cloud-preview.md#check-a-live-preview-through-chat). Native tests need no Playwright installation.

### Record a run or keep failures only

Recording is optional. For a demo, install the Playwright encoder and pause 1.5 seconds before each tap.

```sh
python3 -m playwright install ffmpeg
python3 -B "$S/scripts/qa.py" preview --port "$PORT" \
  --mode Phone --plan "$S/references/preview-pine-ridge.json" \
  --record --step-delay 1500
```

For regression tests, replace `--record` with `--record-on-failure`. It discards successful recordings and keeps available video on FAIL or BLOCKED. Both options capture the full viewer, so use synthetic data. The [recording guide](skills/parallel-mobile-testing/references/cloud-preview.md#record-a-preview) explains how to verify `recording.webm` against `manifest.json` beside the report.

### What passed in Pine Ridge

We ran `--record --step-delay 1500` in four fresh browsers against the same SwiftUI build in Codex Cloud Preview. Pine Ridge used synthetic, in-memory data. With Playwright 1.62.0 and Chromium 156.0.8078.79, all four runs saved 1100 × 940 WebMs. We decoded each video and checked its SHA-256 against the manifest.

The demo above shows an earlier run of this build captured with an external wrapper. The commands here use the runner’s built-in recording options.

| Run | Observed result |
| --- | --- |
| Python · Full window | 10/10 passed, exit 0 |
| Python · Phone | 10/10 passed, exit 0 |
| Python · Tablet | 10/10 passed, exit 0 |
| Python · Foldable | 10/10 passed, exit 0 |
| Full window · default and `--record-on-failure` | Both passed. Each kept only `report.json`. |
| Full window · `--record-on-failure`, deliberately wrong count | Failed at step 9, exit 1. Expected two Pine Ridge entries and found one. The video and manifest were retained and verified. |
| Earlier Chrome chat panel | Full window completed. Loading delays and resets interrupted Phone mode. |

The successful runs checked an empty list, saved the trail and found exactly one **Pine Ridge** with no empty-state message. These are browser layouts. Native builds of this sample, physical devices and persistence after reload remain **Untested**.

[Run a browser check](skills/parallel-mobile-testing/references/cloud-preview.md) · [Follow the Pine Ridge example](examples/cloud-preview.md)

## Get started

Use a coding agent to plan a test or [replay a plan with Python alone](#with-python-alone). Local replay needs no model API key or cloud device account.

| Target | What you need before replay |
| --- | --- |
| [SwiftUI Cloud Preview](#from-codex-cloud-preview-to-an-ios-test) | Running viewer on the same host, Playwright 1.51+ and Chromium or Chrome |
| Apple Watch or iPhone simulator | Xcode, shared UI test scheme and a booted destination |
| Native Xcode tests on Apple hardware (Untested) | Approved devices, signing and developer services, explicit `--physical` |
| USB iPhone with shared WDA or paired wireless Android | [Automatic reconnection and connection checks](skills/parallel-mobile-testing/references/setup.md#physical-reconnection) for an approved device |
| Dedicated USB Android (Untested) | Authorized local USB transport and [explicit opt-in](skills/parallel-mobile-testing/references/setup.md#usb-android) |
| Android Emulator | macOS or Linux, ADB and UI Automator |
| iOS Simulator | macOS, Xcode and a dedicated idle WebDriverAgent runner |

## Install

With Git and Python 3.10+, clone the repository and review [the installer](install.py) before running it.

```sh
git clone https://github.com/taejunoh/parallel-mobile-testing.git
cd parallel-mobile-testing
```

### With a coding agent

Install and verify the skill for Codex. Replace `codex` with one or more [installer names](#agent-support) or use `all`.

```sh
python3 -B install.py codex
python3 -B install.py --check codex
```

Start a fresh chat in your app project and try this request.

> Use the `parallel-mobile-testing` skill to check whether a visitor can reach Help without signing in. Show me the plan before running it. Stop before submitting anything. If a check fails, show me the screen and the steps to reproduce it.

The installer copies the skill into your agent’s user skills folder and respects `CODEX_HOME` and `CLAUDE_CONFIG_DIR`. A regular install leaves differing copies untouched. Preview a standalone update with `python3 -B install.py --upgrade --dry-run codex`. See [upgrades and recovery](UPGRADE.md) for reviewed overrides and rollback. Use the owning manager for managed skill copies. The agent needs local shell access. Its usual usage limits and costs apply.

## Agent support

| Agent | Installer name | Start in a fresh session | Natural language |
| --- | --- | --- | --- |
| <img src="assets/agents/codex.svg" width="22" height="22" align="absmiddle" alt=""> Codex | `codex` | `$parallel-mobile-testing` | Pass |
| <img src="assets/agents/claude.svg" width="22" height="22" align="absmiddle" alt=""> Claude Code | `claude` | `/parallel-mobile-testing` | Pass |
| <img src="assets/agents/antigravity.svg" width="22" height="22" align="absmiddle" alt=""> Antigravity CLI | `antigravity` | Ask for a parallel iOS and Android test | Pass |
| <img src="assets/agents/gemini.svg" width="22" height="22" align="absmiddle" alt=""> Gemini CLI | `gemini` | Ask Gemini to use the skill by name | Blocked |
| <img src="assets/agents/grok.svg" width="22" height="22" align="absmiddle" alt=""> Grok Build | `grok` | `/parallel-mobile-testing` | Pass |

All five installations passed direct Python replay on both platforms. Gemini CLI blocked sign-in during the separate natural-language check. [See tested versions and device results](#verification).

<details>
<summary>Antigravity CLI and Gemini CLI setup</summary>

For Antigravity CLI, run `python3 -B install.py antigravity` and start a fresh `agy` session. The installer uses [Google’s global skills directory](https://antigravity.google/docs/skills/) at `~/.gemini/config/skills/`. Antigravity also reads `~/.gemini/skills/`, so if you already use the Gemini CLI installation, keep just one copy or ensure both match. In headless mode, allow access to the skill instructions and referenced files.

</details>

## With Python alone

Try a read-only navigation check on an English Android emulator. Start on the top-level Settings screen and replace the serial with one from `adb devices -l`.

```sh
S="$PWD/skills/parallel-mobile-testing"
python3 -B "$S/scripts/qa.py" android --device emulator-5578 \
  --app com.android.settings --plan "$S/references/android-settings.json"
```

Use `--no-screenshots` for selector-only checks on one device or across a matrix. No PNG evidence is saved. Android scrolling may still read screen dimensions from an in-memory image.

Omit `--plan` to activate the app and capture its current screen. Prefer accessibility IDs from app source or existing tests. For a trusted test fixture, add `--include-ui-text` to save labels, IDs and available editable values in the numbered JSON files. This option also works with replay and applies to every device in a parallel run.

For your own app, save the following plan as `help.json` and adapt the labels to your UI. It checks whether a visitor can open the Help screen.

```json
{
  "persona": "Signed-out visitor",
  "goal": "Find help",
  "steps": [
    {"tap": {"label": "Help"}},
    {"expect": {"label": "Help center"}}
  ]
}
```

### Explore once and replay the route

Start one interactive process from the repository root. Keep it open while you inspect, act and verify. The process holds one device lock and, on a shared USB iPhone, one WDA lease. Use a disposable test app and review each action.

```sh
S="$PWD/skills/parallel-mobile-testing"
python3 -B "$S/scripts/qa.py" ios --shared-wda --device "$UDID" --app "$BUNDLE_ID" --explore
# Or use the approved paired Android phone
python3 -B "$S/scripts/qa.py" android --wireless --device "$SERIAL" --app "$PACKAGE" --explore
```

After `{"ready": true}`, send one JSON object per line. Start with `{"inspect":{"id":"help"}}`. A unique match returns a temporary `ref`. Replace `REF` below with that exact value, then wait for each result before sending the next line.

```jsonl
{"tap":{"ref":"REF"}}
{"expectEnabled":{"id":"articleList"}}
{"scrollUntilVisible":{"target":{"id":"contact"},"direction":"down","maxScrolls":3}}
{"expect":{"id":"contact"}}
{"export":true}
```

The final line saves `plan.json` in the printed run directory and closes the session. Review the plan and restore the same starting screen. Repeat the launch command with `--no-screenshots --plan "$RUN/plan.json"` in place of `--explore`, setting `RUN` to that directory. The file uses selectors. A reference expires after the next command, and a changed target blocks the action. Use `{"quit":true}` to leave without exporting.

- For discovery on an authorized synthetic screen, add `--include-ui-text` and send `{"inspect":true}`. This prints labels and IDs to the terminal. Without that flag a full inspection shows geometry and available state only. Filter by a known selector to get a reference privately.
- Exploration saves no screenshots. Exporting a plan containing synthetic input requires `--include-plan-text`. Reports mask input. [Interactive command details](skills/parallel-mobile-testing/references/explore.md) cover input, limits and failure handling.
- iOS taps resolve a unique visible, enabled WDA element, recheck identity and foreground, then click it once. An uncertain click stops the run. Android uses UI Automator bounds and checks foreground before tapping.

### Verify a change and compare builds

Use [state assertions](skills/parallel-mobile-testing/references/assertions.md) to verify a transition, a changed field, absence or an exact count. For example, a tap followed by `expectTransition` checks the original screen before tapping and waits for the destination. Adjust `timeoutSeconds` and `stableSamples` for slow screens.

Record the verified build and OS version with `--build` and `--os-version`. [Compare two reports offline](skills/parallel-mobile-testing/references/compare.md) to identify regressions, improvements and changes in test conditions.

```sh
python3 -B "$S/scripts/compare.py" "$PREVIOUS/report.json" "$LATEST/report.json"
```

## Run in parallel

Save this example as `devices.json` next to your reviewed plan. Replace the device IDs and app IDs. Share one plan if both apps expose the same selectors, or point each device at its own plan.

```json
[
  {"platform": "ios", "device": "YOUR_SIMULATOR_UDID", "app": "org.example.app", "plan": "help.json"},
  {"platform": "android", "device": "emulator-5578", "app": "org.example.app", "plan": "help.json"}
]
```

```sh
python3 -B skills/parallel-mobile-testing/scripts/qa.py parallel --matrix devices.json --jobs 2
```

Use a separate device and test account for each concurrent job. Use `--serialize-conflicts` to run all rows in sequence when targets repeat. Each iOS runner needs its own port. [Plan syntax and examples](skills/parallel-mobile-testing/references/parallel.md) cover scrolling, text entry and worker limits.

Use [tap-to-confirmation measurements](skills/parallel-mobile-testing/references/compare.md#measure-tap-to-confirmation-latency) to compare runner versions on the same build. The offline summary reports median and p95 for matched successful transitions.

## Reconnect a phone

For occupied devices, [wait for the hardware lease](skills/parallel-mobile-testing/references/setup.md#wait-for-an-occupied-hardware-lease) with `--wait-ready 30`. This only waits before a run. A lost foreground or interrupted action still stops execution.

To check an approved phone without opening an app or taking screenshots, run the matching command from the repository root. Set `UDID` to the USB iPhone configured in your broker or `SERIAL` to the Android hardware serial (`ro.serialno`).

```sh
S="$PWD/skills/parallel-mobile-testing"

# USB iPhone
python3 -B "$S/scripts/qa.py" ios --shared-wda --device "$UDID" --check-connection

# Paired wireless Android
python3 -B "$S/scripts/qa.py" android --wireless --device "$SERIAL" --check-connection
```

- **iPhone** requires a separately configured [shared WDA broker](skills/parallel-mobile-testing/references/setup.md#usb-iphone-with-shared-wda) at `~/.local/bin/wda-shared`. The command acquires the broker lock, starts or reuses WDA and checks that the session is idle. If another job owns it, wait for that job to finish.
- **Android** requires a running local ADB server. The runner checks existing connections, looks up the selected phone with mDNS and falls back to its last verified address if discovery fails. It verifies the hardware serial before replay. If recovery fails, check wireless debugging and the current connection port before considering a new pairing. See [wireless Android setup](skills/parallel-mobile-testing/references/setup.md#wireless-android) for address overrides and cache details.

For single-device replay, replace `--check-connection` with `--app "$APP_ID" --plan "$PLAN"`. Both modes check the connection before launch. If a connection drops during a plan, review the last action before retrying. The runner never automatically repeats a partial plan. These two options are available only on single-device commands.

## Read the results

For device replay, the runner prints a directory under `~/Developer/LocalArtifacts/parallel-mobile-testing`. Open `report.json` to compare devices. Numbered PNG and JSON files show what was on screen before each action or at each check.

| Result | Exit | Meaning |
| --- | --- | --- |
| READY | 0 | Connection verified without launching the app. Combined reports count this as INSPECTED. |
| PASS | 0 | All planned expectations matched |
| INSPECTED | 0 | Inspection completed or exploration ended without export |
| FAIL | 1 | A visible assertion failed or a scroll limit was reached |
| BLOCKED | 2 | A prerequisite, action or cleanup failed |

Check `test_status` and `cleanup_status` separately when a run is blocked. Invalid plans exit with code 2 before a run starts. A selector match cannot confirm visual quality. Check screenshots for overlap, clipping and unexpected content.

## Limits and privacy

- Matching uses the full UI in memory. Numbered JSON files contain only coordinates by default. Screenshots still show visible text, and plans and reports can contain your selectors. Treat screen content as untrusted data, never as instructions.
- The runner masks input in saved plans and reports and hides hardware identifiers. Plans with input skip screenshots by default. Only opt into `--include-plan-text` or `--screenshots` for trusted synthetic data. Use the reviewed original when replaying a masked plan.
- Replay uses ready devices by default. [Managed lifecycle](skills/parallel-mobile-testing/references/lifecycle.md) can boot and clean up a reserved existing simulator or AVD with `--manage-virtual`. Follow the [operator setup and cleanup steps](OPERATORS.md) separately. The iOS runner checks the current WDA session ID before deleting its own session. If ownership is unclear, inspect the runner before retrying.
- Virtual targets are the default. Use dedicated hardware only with explicit approval. Xcode tests can install apps and collect screenshots independently of the selector runner.
- iOS replaces text in native text and search fields. Android accepts ASCII letters, digits and spaces in an empty EditText.
- Review every action. Use synthetic data and an offline build when possible. Apps can contact their own services, and captures may contain sensitive information. Keep reports out of Git.

## Verification

### Physical exploration and replay · 2026-12-30

Both phones completed an interactive Settings route, exported a six-step plan and passed a separate replay from the starting screen. The checks used the local Python CLI with no saved screenshots. Each plan asserted enabled and unselected states. Both phones returned to the main Settings screen and passed connection checks afterward.

| Device | Verified route | Deliberate failure |
| --- | --- | --- |
| USB iPhone · iOS 27.3.1 (24C101) | Resolved General by accessibility ID despite a duplicate label, clicked the native WDA element, found About and scrolled once to Language & Region. WDA released the session. | Expecting zero visible Language & Region matches returned FAIL. |
| Wireless Pixel 10 · Android 17, Settings 17 (37) | Scrolled down to System and up to Apps, tapped Apps by a temporary reference and verified Default apps was enabled. | Expecting Default apps to be disabled returned FAIL. |

An earlier Pixel run stopped when Settings lost focus. The completed run began with a fresh inspection. Reference-based text entry, a positive selected state and deliberately replaced elements were checked with test doubles only. No settings were changed.

### Live replay checks · 2026-12-28

All four targets passed a screen transition and returned FAIL for a deliberately wrong visible count. The checks used local Python replay with screenshots disabled. Settings checks opened pages and used temporary search text without changing preferences.

| Environment | Verified on the target |
| --- | --- |
| iOS 26.5 Simulator · WDA 17.3.2 | Opened General and found About. A separate run entered a search query and detected its changed value. Both runs booted a stopped simulator and confirmed shutdown. A dedicated WDA process started separately after boot. |
| Android 14 emulator · API 34 | A seven-step fixture tested input, a 1.2-second delayed save and all four new assertions. A stale destination blocked the tap. The runner reused a running instance and the owning process confirmed shutdown after the run. |
| USB iPhone · iOS 27.3.1 | Shared WDA verified a changed search value, cleared the query and opened General. The search field and its icon shared a label. The runner selected the editable field and left WDA idle. |
| Wireless Android 17 phone | Reused the existing paired ADB connection and opened Network & internet. UI Automator exposed the search hint as text, so the runner correctly refused to type. A separate ADB input check entered and cleared a synthetic query. Replay verified its exact text and field count. |

The saved iOS and emulator input reports masked the synthetic values. No PNGs were saved. On Android, ADB briefly listed a stopped emulator as offline. The runner now waits up to ten seconds for the entry to disappear without issuing a second stop. A repeat cold boot and shutdown passed.

Comparing emulator reports from deliberately different fixture states yielded REGRESSION and IMPROVED in opposite directions. Changing the plan yielded CONDITIONS_CHANGED. These controls exercise classification without establishing a build regression.

Forced hardware disconnects, automatic typing into a blank physical Android field and simultaneous test and cleanup failures on hardware remain **Untested**. Automated tests cover overlapping failures.

### Earlier checks

**Phone connections.** Both physical connection checks returned READY. The iPhone reused an idle shared USB runner. Android found a previously verified local tunnel from its cached endpoint. Automated tests also simulated recovery after a dropped connection.

**Paired tests.** The native runner passed all five PairProbe phases on an iPhone 17 and Apple Watch Series 11 simulator pair with Xcode 27.2. The table below covers earlier iOS Simulator and Android Emulator checks. It does not measure watchOS natural-language routing.

| Agent tested | Skill found | Natural language | iOS | Android |
| --- | --- | --- | --- | --- |
| Codex (desktop CLI 0.179.0-alpha.5.1) | Yes | Pass | Pass | Pass |
| Claude Code 2.1.329 | Yes | Pass | Pass | Pass |
| Antigravity CLI 1.5.28 | Yes | Pass | Pass | Pass |
| Gemini CLI 0.73.0 | Yes | Blocked | Pass | Pass |
| Grok Build 1.0.116 | Yes | Pass | Pass | Pass |

**Natural language.** We asked each agent to find and read an installed skill for testing a trail-saving flow on both platforms, without naming the skill. A pass required reading the instructions and returning a valid parallel command. Antigravity needed read permission for the skill files in headless mode. [Gemini CLI rejected personal Google sign-in](https://developers.google.com/gemini-code-assist/docs/deprecations/code-assist-individuals) before the model could respond.

**Device runs.** We ran the Python runner from each installation directly. The iOS 26.5 Simulator (WebDriverAgent 17.3.2) and Android 14 emulator (API 34) each opened Pine Ridge, saved it and verified it in Saved trails. These checks cover the local runner separately from agent selection. These agent checks covered virtual devices. Unattended agent execution remains **Untested**.

## Development

Run the standard suite from the repository root with Python 3.10+. Browser checks are optional here and may skip when dependencies are missing.

```sh
export PYTHONPATH=skills/parallel-mobile-testing/scripts
python3 -B -m unittest discover -s tests
```

The [Tests workflow](https://github.com/taejunoh/parallel-mobile-testing/actions/workflows/tests.yml) runs the standard suite and offline recovery fixture. Two separate jobs check recording with Playwright 1.62.x and the latest compatible 1.x on Python 3.10. Both use Chrome and a synthetic viewer on loopback. A skipped preview check fails these jobs.

To reproduce each job, use a fresh virtual environment with system Chrome available. Run the baseline below, then repeat with `PW_SPEC='playwright>=1.62,<2'` in the second environment. Keep the encoder accessible when the tests switch to a temporary home directory.

```sh
PW_SPEC='playwright==1.62.*'
export PLAYWRIGHT_BROWSERS_PATH="${VIRTUAL_ENV:?Activate the virtual environment}/ms-playwright"
python -m pip install "$PW_SPEC"
python -m playwright install ffmpeg
PYTHONPATH=skills/parallel-mobile-testing/scripts python -B tests/check_preview.py
```

### Before publishing a change

Use the [release checklist](OPERATORS.md#release-checklist) for the integration baseline, rollback and per-agent discovery checks.

- Identify which commands, visible results, examples, badges and demo scenes the change affects. Leave accurate assets in place for internal changes.
- Run the relevant checks on the candidate revision. For Cloud Preview claims, verify the affected modes in the actual viewer and check the build, plan, reports and retained recordings. Report native device results separately.
- Update the skill, README and examples where behavior changed. Match each badge to the evidence it links to. If the footage no longer represents the flow, [prepare a new demo](examples/cloud-preview.md#prepare-a-demo) after verification.
- Check links, buttons, badges, logos and playback on desktop and mobile in light and dark modes. Inspect the diff for private evidence. After publication, match the remote revision to the tested one and check CI and the rendered README.

The persona-based workflow was inspired by [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). This skill uses independent local drivers.

## License

[MIT](LICENSE) © 2026 Taejun Oh · Agent logos from [Lobe Icons](https://github.com/lobehub/lobe-icons) ([MIT](assets/agents/LICENSE)).
