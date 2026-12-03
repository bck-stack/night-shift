# Release Notes — Night Shift v0.1.0

## Highlights

- **Multi-Source Collectors**: Explorer stats & blocks, compact Dashboard node counts/stats/versions, and Portal health with SQLite historical baselines.
- **Grounded Digest & Verifier Subagent**: PyClaw (`openminion==0.1.25`) reporter + numeric verifier subagent + deterministic SQLite tolerance check (`grounding.py`) before Telegram delivery.
- **Multi-Provider Fallback Chain & Portal Compare**: Automatic failover across Portal -> OpenRouter (`OPENROUTER_MODEL`) -> OpenRouter backup -> Ollama, plus side-by-side Portal latency telemetry when `CORTENSOR_API_KEY` is configured.
- **Incident Investigation & Approval Gate**: Deterministic anomaly triggers -> `Handoff` to `investigator` -> `@tool(dangerous=True)` human approval callback with TTL enforcement.
- **Per-Node Operator Watch**: Telegram `/watch`, `/unwatch`, and `/status` joining `/all-node-version-summary` + `/leaderboard` for stale-heartbeat, outdated-version, and low-commit alerts.
- **7-Day Linux VM Supervisor & Public Status Page**: Daily UTC log rotation, disk-cap pruning, exponential outage backoff, atomic heartbeat/resume, `night-shift status-page`, and `night-shift replay`.
