# Local Mobile QA

Explore mobile flows with a Codex skill and replay them across local iOS Simulators and Android emulators. The standalone Python CLI also runs directly from a terminal or another agent with shell access. Start with a user goal, inspect the screen, then save a short sequence of taps and visible expectations. Each run preserves a local screenshot, UI nodes and a JSON report.

> Use $local-mobile-qa to check whether a first-time visitor can reach the help screen without signing in. Stop before submitting anything. Save a reproducible plan and show the failing screen if the route breaks.

## Install

From a reviewed checkout, copy the skill to Codex. This example refuses to replace an existing installation. Open a fresh Codex session afterward.

```sh
dest="${CODEX_HOME:-$HOME/.codex}/skills"
mkdir -p "$dest"
test ! -e "$dest/local-mobile-qa" && cp -R skills/local-mobile-qa "$dest/"
```

Requires Python 3.10+ on macOS or Linux. Android uses ADB and UI Automator. iOS requires macOS, Xcode and an idle local WebDriverAgent runner on the target simulator. See [device setup and smoke tests](skills/local-mobile-qa/references/setup.md). Set S to the installed skill directory before using those commands.

## Replay without an AI call

```sh
S="${CODEX_HOME:-$HOME/.codex}/skills/local-mobile-qa"
python3 -B "$S/scripts/qa.py" android --device "$SERIAL" --app "$PACKAGE"
python3 -B "$S/scripts/qa.py" android --device "$SERIAL" --app "$PACKAGE" --plan "$PLAN"
```

The first command opens the app and inspects its current screen. The second runs a reviewed JSON file. For example, given a button with the resource ID below and an English destination label, a plan might look like this.

```json
{
  "persona": "Visitor",
  "goal": "Reach help while signed out",
  "steps": [
    {"tap": {"id": "com.example.app:id/help"}},
    {"expect": {"label": "Help center"}}
  ]
}
```

Plans use exact IDs or labels on visible controls. Return codes are 0 for inspection or pass, 1 for an unmet expectation and 2 for blocked execution. Use the run's report.json to distinguish inspection from a test. Check the screenshots separately. Physical devices and automatic locale changes are outside this release.

The runner uses the Python standard library, with no model API key, CI account or cloud device service. Codex usage and any network activity by the tested app remain separate. Use test data. Captures under ~/Developer/LocalArtifacts/local-mobile-qa may contain private content. Review every plan before execution, since taps can change app state.

## Parallel testing

[Plan syntax and parallel examples](skills/local-mobile-qa/references/parallel.md) cover vertical scrolling, text entry and per-device reports. iOS replaces a native text or search field. Android requires an empty EditText and accepts ASCII letters, digits and spaces. Use synthetic data only.

```sh
python3 -B "$S/scripts/qa.py" parallel --matrix "$MATRIX" --jobs 2
```

The two-device flow was exercised on an iPhone 16 simulator running iOS 26.5 and a Pixel 6 emulator running Android API 34. Separate offline fixture apps showed a field after scrolling, returned to the first row, and displayed the typed value after scrolling again. Both devices ran concurrently. These checks cover the runner and fixture flows. Recheck selectors and behavior on each app.

## Development

```sh
PYTHONPATH=skills/local-mobile-qa/scripts python3 -B -m unittest discover -s tests
```

The unit tests use local fixtures. The bundled Settings examples were checked separately on Android API 34 and iOS 26.5 with WebDriverAgent 17.3.2. Labels and identifiers may vary by image, locale and OS.

Inspired by the persona-based testing approach in [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). This independent implementation uses local device drivers and the current Codex session.
