# Cortensor Night Shift

**Night Shift** is an OpenMinion `0.1.24` Python SDK operations agent that watches Cortensor's public network signals 24/7, stores structured 15-minute metrics in SQLite, runs deterministic numeric grounding before publishing morning community digests to Telegram, drafts human-gated incident reports via an Investigator handoff, and records unattended endurance telemetry.

> Live Telegram channel: pending deployment (configure `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`).

## What It Does

1. **Continuous Signal Collection (`collectors.py`, `storage.py`)**: Polls Cortensor Explorer API (`explorer.cortensor.network/api/v2/stats`, `/blocks`), compact Dashboard API endpoints (`db-be-mainnet1.cortensor.network/active-nodes-count`, `/active-nodes-stats`, `/all-node-version-summary`), and Cortensor Portal health (`api.cortensor.app/health`), storing raw JSON snapshots and time-series metrics in SQLite. See [`docs/SOURCES.md`](docs/SOURCES.md).
2. **Grounded Morning Digest (`agent.py`, `grounding.py`, `telegram.py`)**: Summarizes 24h changes against 7-day rolling baselines and compares against stored SQLite numbers before sending to Telegram. Ungrounded or fabricated numbers trigger a strict correction retry or block publication.
3. **Human-Gated Incident Flow (`incidents.py`)**: Flags sustained outages, active-node drops (`>20%` vs 7-day median), and block-time spikes (`>2x` baseline), delegates triage to a dedicated `investigator` agent via OpenMinion `Handoff`, and requires human approval via a `@tool(dangerous=True)` gate with TTL expiry.
4. **Unattended Endurance Supervisor (`diagnostics.py`, `endurance.py`)**: Runs continuous supervision loops, logs structured JSONL telemetry (`runs/<date>/events.jsonl` & `summary.json`), monitors RSS memory / SQLite growth / disk space / `openminion doctor --json`, and ships reproducible fault-injection drills.

## Quick Start

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
pytest -v
```

## CLI Usage

```bash
night-shift collect
night-shift report --no-telegram
night-shift doctor
night-shift fault-inject --date test-faults
night-shift supervise --duration-minutes 120 --collect-interval 300 --diag-interval 1800
night-shift replay runs/2026-12-02
```

## Reproducing the Endurance Soak & Fault Drills

1. Configure `.env` with `CORTENSOR_API_KEY` (Portal), `OPENROUTER_API_KEY` + `OPENROUTER_MODEL`, or local `ollama`.
2. Run the 6 reproducible failure drills: `night-shift fault-inject --date 2026-12-02-faults`
3. Start an unattended run: `night-shift supervise --duration-minutes 10080` (7 days, 15-minute collection interval).
4. Re-derive stats and verify zero report drift from raw logs: `night-shift replay runs/<YYYY-MM-DD>`

## Model Providers

Switchable via `.env` without code edits:
- `cortensor-portal` (`CORTENSOR_API_KEY`)
- `openrouter` (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`)
- `ollama` (local fallback, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`)

## Documentation & License

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — Component diagram, data split, and safety gates
- [`docs/SOURCES.md`](docs/SOURCES.md) — Verified Cortensor API endpoints and example payloads
- [`docs/FIELD-REPORT.md`](docs/FIELD-REPORT.md) — OpenMinion `0.1.24` field evaluation, endurance telemetry, and bug log
- [`docs/DEMO.md`](docs/DEMO.md) — 3-minute demo script
- [MIT License](LICENSE)
