# Mobile UI testing for iOS and Android

Run the same test on iOS and Android in parallel. Use a coding agent to explore your app, then replay the steps locally with Python and compare screenshots and results.

[![Two devices save Pine Ridge and verify it appears in the saved list.](assets/demo.gif)](assets/demo.mp4)

[Watch the 20-second demo](assets/demo.mp4) · [Read the test plan](examples/save-trail.json) · [Set up a device](skills/parallel-mobile-testing/references/setup.md)

Each device gets its own screenshots, UI tree and JSON report. Replay requires no model API key or cloud device account.

In the recording, two workers open **Pine Ridge** in Outpost, an offline demo app. They save the trail, open the saved list and check that Pine Ridge appears. The iOS Simulator and Android Emulator ran together. The tap indicators and results are overlays. The last iOS view holds on a screenshot from the same run.

## Get started

Use Python 3.10+ on macOS or Linux. For Android, start a local emulator with ADB and UI Automator. For iOS, use macOS, Xcode and an idle WebDriverAgent runner on a simulator. [Device setup and sample runs](skills/parallel-mobile-testing/references/setup.md) cover both platforms.

### With a coding agent

From a reviewed checkout, install the skill for the agents you use. Replace `codex` with any combination of the names below, or use `all`.

```sh
python3 -B install.py codex
python3 -B install.py --check codex
```

| Agent | Installer name | Start in a fresh session |
| --- | --- | --- |
| Codex | `codex` | `$parallel-mobile-testing` |
| Claude Code | `claude` | `/parallel-mobile-testing` |
| Gemini CLI | `gemini` | Ask Gemini to use the parallel-mobile-testing skill |
| Grok Build | `grok` | `/parallel-mobile-testing` |

> Use the `parallel-mobile-testing` skill to check whether a visitor can reach Help without signing in. Show me the plan before running it. Stop before submitting anything. If a check fails, show me the screen and the steps to reproduce it.

The installer copies the skill into your agent’s user skills folder and respects `CODEX_HOME` and `CLAUDE_CONFIG_DIR`. It leaves differing copies untouched. Review and move an old copy aside before updating. The agent needs local shell access. Its usual usage limits and costs apply.

### With Python alone

Try a read-only navigation check on an English Android emulator. Start on the top-level Settings screen and replace the serial with one from `adb devices -l`.

```sh
S="$PWD/skills/parallel-mobile-testing"
python3 -B "$S/scripts/qa.py" android --device emulator-5578 \
  --app com.android.settings --plan "$S/references/android-settings.json"
```

Omit `--plan` to activate the app and capture its current screen. Use the resulting labels or accessibility IDs to write a plan. This example checks that the user reached the help screen.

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

Use a separate device and test account for each job. Each iOS runner needs its own port. [Plan syntax and examples](skills/parallel-mobile-testing/references/parallel.md) cover scrolling, text entry and worker limits.

## Read the results

The runner prints a directory under `~/Developer/LocalArtifacts/parallel-mobile-testing`. Open `report.json` to compare devices. Numbered PNG and JSON files show what was on screen before each action or at each check.

| Result | Exit | Meaning |
| --- | --- | --- |
| PASS | 0 | All planned expectations matched |
| INSPECTED | 0 | Screen captured without a test plan |
| FAIL | 1 | An expected element was missing |
| BLOCKED | 2 | A device, driver or action could not proceed |

Invalid plans exit with code 2 before a run starts. A selector match cannot confirm visual quality. Check screenshots for overlap, clipping and unexpected content.

## Limits and privacy

- Use simulators and emulators. Physical devices are excluded.
- iOS replaces text in native text and search fields. Android accepts ASCII letters, digits and spaces in an empty EditText.
- Review every action. Use synthetic data and an offline build when possible. Apps can contact their own services, and captures may contain sensitive information. Keep reports out of Git.

## Development

```sh
PYTHONPATH=skills/parallel-mobile-testing/scripts python3 -B -m unittest discover -s tests
```

Before the rename, we checked skill discovery in Codex CLI 0.142.5, Claude Code 2.1.329, Gemini CLI 0.73.0 and Grok Build 1.0.116. We tested the Python runner directly on iOS 26.5 with WebDriverAgent 17.3.2 and Android API 34. Automatic model selection and tool approvals can vary by host.

The persona-based workflow was inspired by [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). This skill uses independent local drivers.
