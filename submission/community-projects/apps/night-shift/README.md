# Cortensor Night Shift (`apps/night-shift`)

Autonomous OpenMinion `0.1.24` Python operations monitor for the Cortensor network:

- Collects 15-minute live snapshots from Explorer API (`api/v2/*`), Dashboard API (`db-be-mainnet1.cortensor.network`), and Portal `/health`.
- Generates plain-language Telegram morning digests with strict deterministic SQLite numeric verification (`grounding.py`).
- Delegates threshold anomalies via OpenMinion `Handoff` to an `investigator` agent, holding public incident notes behind `@tool(dangerous=True)` human approval with TTL expiration.
- Ships a reproducible endurance supervisor, JSONL replay command, and 6 fault-injection drills.

## Quick Start

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
pytest -v
night-shift supervise --duration-minutes 120
```
