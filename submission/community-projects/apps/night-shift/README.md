# Cortensor Night Shift (`apps/night-shift`)

Autonomous **PyClaw (`openminion`)** operations monitor, morning digest reporter, and per-node operator watch service for the Cortensor network.

[![MIT License](https://img.shields.io/badge/license-MIT-green.svg)](./LICENSE)
[![Status](https://img.shields.io/badge/status-active-success.svg)](./STATUS.md)

## Overview

- Collects 15-minute telemetry from Cortensor Explorer (`api/v2/*`), Dashboard backend (`db-be-mainnet1.cortensor.network`), and Portal `/health`.
- Generates phone-friendly Telegram morning reports with `"What changed since yesterday"` diffs, deterministic numeric grounding (`grounding.py`), and a second **PyClaw Verifier** subagent.
- Provides private per-node operator alerts and live Q&A via Telegram (`/watch <0xAddress>`, `/unwatch`, `/status`, `/ask <question>` polled every 10 seconds) backed by live `/all-node-version-summary` + `/leaderboard` joins and the stored metric, Portal probe and incident records (verified live; legacy `/stats/node/{address}` returns HTTP 404).
- Publishes a public status page every hour (https://bck-stack.github.io/night-shift/status/) tracking uptime %, collector latency, provider fallback switches, recoveries, and 7-day Portal requests served.
- Cortensor Portal (`api.cortensor.app/v1`, `gemma4` from 4–8 Dec and `oss-20b` since 8 Dec 19:39 UTC) runs side by side on every morning report, plus a daily 4-model probe (`gemma4`, `oss-20b`, `oss-120b`, `qwen`). OpenRouter (Gemini 2.5 Flash-Lite) drafts the posted report because full OpenMinion turns on Portal rarely finish: from 10 to 16 Dec `oss-20b` answered 7 of 7 direct calls (21 to 46 s) and finished 2 of 7 side-by-side turns inside the 300 s limit.
- Unattended run on a Debian 12 `e2-micro` VM since 3 Dec 2026 08:02 UTC (`0` crash restarts); a small offline sample (`runs/sample-soak/`, 61 events) and a 20-turn OpenRouter benchmark (`runs/openrouter-20-turns/`) are committed for `replay`.

## Building Blocks Tested

| PyClaw (OpenMinion) Building Block | How Night Shift Uses It | Status |
| --- | --- | --- |
| `@tool` & `@tool(dangerous=True)` | Read-only `read_recent_snapshots` / `read_metric_baseline` for the investigator, `get_audit_inputs` for the verifier, approval-gated `publish_incident_note` | Verified |
| `Agent` + `APIRuntime` | Morning reporter, `/ask` assistant, `investigator`, and numeric `verifier` subagent with provider fallback chain | Verified |
| Models (fallback + Portal) | OpenRouter primary/backup + Ollama + daily 4-model Cortensor Portal probe & side-by-side turn | Verified |
| Sessions & `single-process` | Per-workflow session IDs (`morning-*`, `ask-*`, `inv-*`, `approve-*`) + `sessions timeline --json` | Verified |
| `Handoff` (Delegation) | `build_coordinator_with_handoff` delegates threshold breaches to `investigator` in `draft_incident_note` | Verified |
| Permissions (`approval_callback` + TTL) | Human confirmation gate (`night-shift incidents` / `approve` / `reject` + admin Telegram commands) with durable approval events | Verified |
| Memory (`write_record`, `list`, `memctl`) | Stores each delivered morning report in `agent:night-shift`, reads it back next morning, runs daily `memctl consolidate` (upstream fix PR #982) | Verified |
| Tasks (task entry) | Exercised on every turn; documented 1,024-char quote cap and freshness classifier interactions (#719, #726) | Verified |
| Diagnostics (`openminion doctor --json`) | Polled hourly alongside RSS / SQLite / disk probes and 7-day snapshot payload pruning | Verified |
| Skills (`SKILL.md`) | Intentionally not used — numeric rules are enforced in code (`grounding.py`, line check, verifier) | Documented |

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
night-shift ask --no-model "What is the current block time and active node count?"
night-shift incidents
night-shift status-page --out docs/status
```

## Demo Video

- **Working example now**: the live channel https://t.me/cortensor_night_shift (one report every morning at 09:00 UTC) and the hourly status page https://bck-stack.github.io/night-shift/status/.
- **Walkthrough video (2 min)**: https://youtu.be/7s4f-yDdH44

## License

MIT License — see [`LICENSE`](./LICENSE).
