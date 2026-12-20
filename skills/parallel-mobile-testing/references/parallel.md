# Scroll, enter text and run devices together

A plan contains 1–50 steps. Finish with an exact visible expectation. Here the app updates a separate label when its text field changes.

```json
{
  "persona": "Visitor",
  "goal": "Reach the query field and check the preview",
  "steps": [
    {"scroll": "down"},
    {"expect": {"label": "Query"}},
    {"scroll": "up"},
    {"expect": {"label": "Row 1"}},
    {"scroll": "down"},
    {"input": {"target": {"id": "query"}, "text": "Finch 42"}},
    {"expect": {"label": "Result Finch 42"}}
  ]
}
```

Use selectors from your app. A scroll performs one vertical gesture near the center. Down reveals later content. Up returns toward the beginning. The distance depends on the app and OS. Check an anchor after scrolling. A recorded gesture alone does not prove movement.

Input requires exactly one visible enabled native field. Choose an exact id or label. For Android, an example step is `{"input":{"target":{"label":"Query"},"text":"Finch 42"}}`.

- iOS replaces the contents of a TextField or SearchField using WDA. Use only disposable test fields. A failed replacement may leave a field empty. Character support depends on the simulator and keyboard.
- Android requires a blank EditText and accepts ASCII letters, numbers and spaces. UI Automator can expose hints as existing text. The driver blocks those fields.
- Use 1–128 printable characters on one line. No automatic Return key. An app may still act on text changes. Never supply secrets, personal information or real account data. Plans, screenshots, UI trees and device processes can expose input.

## Parallel execution

Place the following JSON array beside two reviewed plans, then replace the sample identifiers. Each plan path resolves relative to the matrix file. Use the device setup guide first.

```json
[
  {"platform":"ios","device":"00000000-0000-0000-0000-000000000001","port":8100,"app":"org.example.app","plan":"ios.json"},
  {"platform":"android","device":"emulator-5578","app":"org.example.app","plan":"android.json"}
]
```

```sh
python3 -B "$S/scripts/qa.py" parallel --matrix "$MATRIX" --jobs 2 --no-screenshots
```

The default is two workers. Choose 1–8 according to local capacity. Use separate accounts and test state. Repeated device IDs and repeated iOS ports are rejected before launch. For multiple iOS targets verify that each WDA instance actually listens on its intended port. No emulator, agent or model session is provisioned by this command.

The top-level report.json links to each device folder. Compare actions_started and actions_finished to verify overlap. A blocked or failed device does not cancel other jobs. BLOCKED takes precedence over FAIL in the aggregate exit code. Inspect each device result. Invalid plans return exit 2 before any device runs or reports are created.
