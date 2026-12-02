# Release Notes — Night Shift v0.1.0

## Highlights

- **Multi-Source Collectors**: Explorer stats & blocks, compact Dashboard node counts/stats/versions, and Portal health with SQLite historical baselines.
- **Grounded Digest Agent**: OpenMinion `0.1.24` SDK agent (`@tool`, sessions, memory) paired with numeric verification against SQLite before Telegram delivery.
- **Incident Investigation & Approval Gate**: Deterministic anomaly triggers -> `Handoff` to `investigator` -> `@tool(dangerous=True)` approval callback with TTL enforcement.
- **Endurance & Replay**: Structured JSONL telemetry (`events.jsonl`, `summary.json`), OpenMinion `doctor` resource probes, 6 fault-injection drills, and `night-shift replay`.
