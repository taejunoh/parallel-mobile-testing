# TapTandem

Explore mobile flows with Codex, Claude Code, Gemini CLI or Grok Build and replay them across local iOS Simulators and Android emulators. The standalone Python CLI also runs directly from a terminal or another agent with shell access. Start with a user goal, inspect the screen, then save a short sequence of taps and visible expectations. Each run preserves a local screenshot, UI nodes and a JSON report.

> Use $taptandem to check whether a first-time visitor can reach the help screen without signing in. Stop before submitting anything. Save a reproducible plan and show the failing screen if the route breaks.

## Install

Run the installer from a reviewed checkout. Select one or more agents, or use `all` for all four. It copies the skill only. Install your preferred CLI separately. No dependencies or credentials are installed by this script.

```sh
python3 -B install.py claude gemini grok
python3 -B install.py --check claude gemini grok
```

| Host | Install target | Default skill folder | Try in a new session |
| --- | --- | --- | --- |
| Codex | `codex` | `~/.codex/skills/taptandem` | `$taptandem` |
| Claude Code | `claude` | `~/.claude/skills/taptandem` | `/taptandem` |
| Gemini CLI | `gemini` | `~/.gemini/skills/taptandem` | Ask Gemini to use the taptandem skill |
| Grok Build | `grok` | `~/.grok/skills/taptandem` | `/taptandem` |

Use `python3 -B install.py all` to include Codex. The installer respects CODEX_HOME and CLAUDE_CONFIG_DIR. It refuses to replace modified installations. To update, review and move your existing copy outside the discovery directory first. Open a fresh session. Check Claude with `/skills`, Gemini with `gemini skills list` and Grok with `grok inspect`. File verification alone cannot confirm a host has enabled the skill.

Try “Use TapTandem to inspect the current test app, then suggest a safe navigation check.” The agent needs local shell access. Review actions before running them. Model use follows your provider's plan. Replay the same reviewed plan with Python alone to avoid additional model calls.

Requires Python 3.10+ on macOS or Linux. Android uses ADB and UI Automator. iOS requires macOS, Xcode and an idle local WebDriverAgent runner on the target simulator. See [device setup and smoke tests](skills/taptandem/references/setup.md). Set S to the installed skill directory before using those commands.

## Replay without an AI call

```sh
S="$PWD/skills/taptandem"  # From this checkout, or use the installed folder above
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

The runner uses the Python standard library, with no model API key, CI account or cloud device service. Agent usage and any network activity by the tested app remain separate. Use test data. Captures under ~/Developer/LocalArtifacts/taptandem may contain private content. Review every plan before execution, since taps can change app state.

## Parallel testing

[Plan syntax and parallel examples](skills/taptandem/references/parallel.md) cover vertical scrolling, text entry and per-device reports. iOS replaces a native text or search field. Android requires an empty EditText and accepts ASCII letters, digits and spaces. Use synthetic data only.

```sh
python3 -B "$S/scripts/qa.py" parallel --matrix "$MATRIX" --jobs 2
```

The two-device flow was exercised on an iPhone 16 simulator running iOS 26.5 and a Pixel 6 emulator running Android API 34. Separate offline fixture apps showed a field after scrolling, returned to the first row, and displayed the typed value after scrolling again. Both devices ran concurrently. These checks cover the runner and fixture flows. Recheck selectors and behavior on each app.

## Host verification

We checked skill discovery with Codex CLI 0.142.5, Claude Code 2.1.329, Gemini CLI 0.73.0 and Grok Build 1.0.116. Each installed copy ran a local Android Settings navigation test and an iOS Settings check. These checks cover discovery and direct Python execution. They do not measure model-driven selection or tool approval behavior.

## Development

```sh
PYTHONPATH=skills/taptandem/scripts python3 -B -m unittest discover -s tests
```

The unit tests use local fixtures. The bundled Settings examples were checked separately on Android API 34 and iOS 26.5 with WebDriverAgent 17.3.2. Labels and identifiers may vary by image, locale and OS.

Inspired by the persona-based testing approach in [mobile-agent-testers](https://github.com/pierridotite/mobile-agent-testers). This independent implementation uses local device drivers and the current Codex session.
