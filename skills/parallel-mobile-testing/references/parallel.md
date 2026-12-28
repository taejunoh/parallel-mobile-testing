# Scroll, enter text and run devices together

A plan contains 1–50 steps. Finish with an exact visible expectation. For transitions, changes, counts and timing see [assertions](assertions.md). Here the app updates a separate label when its text field changes.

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
- Use 1–128 printable characters on one line. No automatic Return key. An app may still act on text changes. Never supply secrets, personal information or real account data. The runner masks input in its saved plan and reports. A masked plan contains null input and cannot be replayed. Use the original reviewed source for another run. `--include-plan-text` keeps an unmasked plan copy. Plans with input skip PNGs unless `--screenshots` is explicit. Raw UI capture, screenshots, original plans and device processes can expose text.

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

The default is two workers. Choose 1–8 according to local capacity. Use separate accounts and test state. Repeated device IDs, managed AVD names or repeated iOS ports are rejected by default. Use `--serialize-conflicts` to run every row sequentially in file order, including repeated targets. The runner still checks cross-process locks. For multiple iOS targets verify that each WDA instance actually listens on its intended port. For optional boot and cleanup of existing dedicated targets see [virtual lifecycle](lifecycle.md).

The top-level report.json links to each device folder. Compare actions_started and actions_finished to verify overlap. A blocked or failed device does not cancel other jobs. BLOCKED takes precedence over FAIL in the aggregate exit code. Inspect each device result. Invalid plans return exit 2 before any device runs or reports are created.


Each row may supply verified `build` and `os_version` strings for [comparison](compare.md). A job records its own `run_id`, `test_status` and `cleanup_status`. A cleanup error makes the overall status BLOCKED and preserves the original test result. Inspect `error` and `cleanup_errors` separately. Device keys and plan digests can link local runs. Keep all evidence private.
