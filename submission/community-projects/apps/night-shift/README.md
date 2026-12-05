# Cortensor Night Shift (`apps/night-shift`)

Autonomous **PyClaw (`openminion`)** operations monitor, morning digest reporter, and per-node operator watch service for the Cortensor network.

[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)
[![Status](https://img.shields.io/badge/status-active-success.svg)](./STATUS.md)

## Overview

- Collects 15-minute telemetry from Cortensor Explorer (`api/v2/*`), Dashboard backend (`db-be-mainnet1.cortensor.network`), and Portal `/health`.
- Generates phone-friendly Telegram morning reports with `"What changed since yesterday"` diffs, deterministic numeric grounding (`grounding.py`), and a second **PyClaw Verifier** subagent.
- Provides private per-node operator alerts via Telegram (`/watch <0xAddress>`, `/unwatch`, `/status`) backed by live `/all-node-version-summary` and `/leaderboard` joins (verified live; legacy `/stats/node/{address}` returns HTTP 404).
- Publishes a public status page every hour (https://bck-stack.github.io/night-shift/status/) tracking uptime %, collector latency, provider fallback switches, recoveries, and Portal requests served.
- Cortensor Portal (`api.cortensor.app/v1`, `gemma4`) runs side by side on every morning report since 4 Dec 2026 23:11 UTC, with latency and grounding logged. OpenRouter (Gemini 2.5 Flash-Lite) still drafts the posted report, because Portal models took 39 to 49 s for a short report and did not finish the full draft inside the 90 s turn limit.
- 7-day unattended run on a Debian 12 `e2-micro` VM since 3 Dec 2026 08:02 UTC; a small offline sample (`runs/sample-soak/`, 61 events) and a 20-turn OpenRouter benchmark (`runs/openrouter-20-turns/`) are committed for `replay`.

## Building Blocks Tested

| PyClaw (OpenMinion) Building Block | How Night Shift Uses It | Status |
| --- | --- | --- |
| `@tool` & `@tool(dangerous=True)` | Read-only signal/baseline queries + approval-gated `publish_incident_note` | Verified |
| `Agent` + `APIRuntime` | Reporter, `investigator`, and numeric `verifier` subagent with provider fallback chain | Verified |
| `Handoff` | Routes threshold breaches to specialized `investigator` agent | Verified |
| `approval_callback` + TTL | Human confirmation gate before any public Telegram incident note | Verified |
| Memory (`write_record`, `list`) | Stores each delivered morning report in the `agent:night-shift` scope and reads it back the next morning | Verified from 4 Dec; earlier calls used pre-0.1.25 signatures (field report item 11) |
| `openminion doctor --json` | Polled hourly alongside RSS / DB / disk probes inside supervisor | Verified (with workarounds noted in field report) |

## OpenMinion SDK workflow

1. **Deterministic collection**: Python pollers (`collectors.py`) run every 15 minutes and persist raw numbers to SQLite (`storage.py`), avoiding high-token LLM loops on routine telemetry.
2. **Rare agent turns**: `Agent.run` runs only for morning digests, anomaly triage (`Handoff`), and numeric auditing (`verifier` subagent), with a failover chain Portal -> OpenRouter primary (`OPENROUTER_MODEL`) -> OpenRouter backup -> Ollama -> deterministic report. On the live VM OpenRouter drafts and Portal runs the same prompt side by side.
3. **Dual verification**: Every candidate report passes deterministic regex/tolerance checking (`verify_report_grounding`) AND `verifier` subagent inspection (`APPROVED` / `CORRECTED` / `BLOCKED`) before delivery.

## What We Learned

1. **Split numerical metrics from LLM memory**: Keeping 15-minute time-series in SQLite avoids OpenMinion `memory_v2`'s `memory_max_facts=200` cap and gives the grounding check exact numbers to compare against.
2. **Account for 3x internal LLM calls per `Agent.run`**: Real 20-turn measurements on OpenRouter (Gemini 2.5 Flash-Lite) averaged `3` LLM calls per turn (`entry`, `freshness_classify`, `reflect`). Deterministic polling keeps weekly inference affordable.
3. **Use compact endpoints over full-history dumps**: Avoiding `db-be-mainnet1/network-stats` (`38 MB`) keeps Linux VM RSS safely inside `145 MB` under `MemoryMax=700M`.
4. **Harden supervisor for Linux `e2-micro` (1 GB RAM)**: Daily UTC log rotation, disk-cap pruning, exponential outage backoff, atomic `heartbeat.json`, and `supervisor_state.json` resume keep multi-day runs steady.

## How to Run

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
pytest -v
night-shift collect
night-shift report --no-telegram --no-model
night-shift status-page --out docs/status
```

## Demo Video

- **Working example now**: the live channel https://t.me/cortensor_night_shift (one report every morning at 09:00 UTC) and the hourly status page https://bck-stack.github.io/night-shift/status/.
- **Walkthrough video**: recorded after the 7-day run closes on 10 Dec 2026, so it can show the full week; this README will link it.

## License

MIT License — see [`LICENSE`](./LICENSE).
