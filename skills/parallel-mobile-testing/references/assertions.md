# Verify a visible change

Use an exact `id` or `label` selector from trusted app code. Existing `expect` checks the current screen only. When testing a change, choose a condition that cannot already be true at the start.

```json
{
  "persona": "Editor",
  "goal": "Save a draft and verify a single confirmation",
  "timeoutSeconds": 12,
  "stableSamples": 2,
  "steps": [
    {"tap": {"id": "save"}},
    {"expectAbsent": {"id": "spinner"}},
    {"expectTransition": {"from": {"id": "draft"}, "to": {"id": "saved"}}},
    {"expectChanged": {"target": {"id": "revision"}, "field": "label"}},
    {"expectCount": {"target": {"id": "confirmation"}, "count": 1}}
  ]
}
```

Each assertion uses a fresh visible tree. Multiple assertions following an action share its last pre-action observation until the next tap, scroll or input. A missing or invalid baseline blocks the action itself. This prevents a stale confirmation from triggering another save.

| Step | What the runner verifies |
| --- | --- |
| `expect` | At least one visible node matches. |
| `expectAbsent` | No visible node matches. This alone does not establish that a spinner ever appeared. |
| `expectTransition` | The source was visible and the destination absent before the action. The destination then appears and the source disappears. |
| `expectChanged` | Use a stable ID for a changed `label` on either platform. For a changed `value` on iOS, use an ID or a stable label that identifies one nonsecure editable field. A decorative icon sharing the label is ignored. An ambiguous or unreadable field blocks verification. |
| `expectCount` | Exactly the given nonnegative number of visible nodes match, including duplicates. |

The scope is the current readable accessibility tree. Off-screen content and secure fields may be omitted. Empty or unlabeled trees cannot prove absence. Check independent data when verifying persistence or delivery.

## Check state and find off-screen controls

```json
{
  "persona": "Reader",
  "goal": "Find an available, unselected category",
  "timeoutSeconds": 30,
  "steps": [
    {"scrollUntilVisible": {"target": {"id": "books"}, "direction": "down", "maxScrolls": 4}},
    {"expectEnabled": {"id": "books"}},
    {"expectSelected": {"target": {"id": "books"}, "value": false}}
  ]
}
```

Both state assertions accept a selector for true or an explicit target and Boolean value. A missing control or unavailable state cannot satisfy false. Duplicate matches block the check. Android uses the UI Automator selected flag separately from checked. iOS can query the resolved WDA element when the hierarchy omits selection. Allow extra time for slow hardware.

`scrollUntilVisible` checks before moving and after every gesture. Use `up` or `down` and a bound of 1–10. A visible match takes zero gestures. The report records the actual number in `scrolls`. Exhaustion returns FAIL. Each observation has its own polling budget. Finish the plan with an assertion.

## Waiting for the UI

`timeoutSeconds` sets a per-step polling budget of 1–60 whole seconds, default 6. A driver request in progress can take longer. The runner checks immediately and polls at intervals of up to 250 ms. Only observations repeat. It issues each gesture once.

`stableSamples` requires 1–5 consecutive matching observations. By default the new assertions and actions after a previous action require two samples. The first action and legacy `expect` require one. Stability applies to the requested condition, including the changed value or tap position. Scroll and input use visible labels, IDs and coordinates. Animated regions can delay stability. Use a dedicated readiness selector before an action when the application exposes one.

A readable screen that misses an expectation by the deadline yields FAIL. A missing action target, unreadable tree or unsafe baseline yields BLOCKED. Observed comparison values stay in memory unless UI text or screenshots are captured.
