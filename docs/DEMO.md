# Cortensor Night Shift — 3-Minute Demo Script

## Setup

```bash
cd cortensor-night-shift
.venv\Scripts\pytest -v
```

## Walkthrough (3 Minutes)

1. **0:00–0:45 — Live Network Telemetry Collection & SQLite Baselines**
   - Run `.venv\Scripts\night-shift collect` to pull live JSON from Explorer (`api/v2/stats`, `/blocks`), Dashboard (`db-be-mainnet1.cortensor.network`), and Portal `/health`.
   - Show `.venv\Scripts\night-shift doctor` output reporting OpenMinion subsystem checks plus host RSS (`~144 MB`), SQLite DB size (`~2.0 MB`), and free disk space.
2. **0:45–1:30 — Grounded Digest & Guardrails**
   - Run `.venv\Scripts\night-shift report --no-telegram` (or inspect `runs/2026-12-02/events.jsonl`).
   - Show how `grounding.py` cross-checks every cited figure against stored SQLite numbers + rolling 7-day baselines, rejecting hallucinated claims before Telegram dispatch.
3. **1:30–2:15 — Investigator Handoff & Human-Gated Incident Flow**
   - Walk through `src/night_shift/incidents.py`: anomaly thresholds trigger an OpenMinion `Handoff` to `investigator`, producing an incident note held behind a `@tool(dangerous=True)` approval callback with strict TTL expiry.
4. **2:15–3:00 — Reproducible Fault Drills & Endurance Replay**
   - Run `.venv\Scripts\night-shift fault-inject --date 2026-12-02-faults` showing all 6 resilience drills (`model_endpoint_outage`, `network_drop`, `mid_turn_restart`, `disk_warning`, `malformed_upstream_json`, `expired_approval`) recover cleanly.
   - Run `.venv\Scripts\night-shift replay runs\2026-12-02` summarizing multi-cycle live telemetry (`60/60` collections OK, `grounding_ok: true`, `drifts: []`, `restarts: 0`).
