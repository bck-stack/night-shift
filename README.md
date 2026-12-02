# Cortensor Night Shift

Night Shift is an OpenMinion 0.1 Python SDK agent that monitors Cortensor's public network signals around the clock, writes a grounded plain-language morning report for the community on Telegram, drafts anomaly incident notes gated by human approval, and logs endurance telemetry across multi-day unattended runs.

Live Telegram channel: pending deployment (configure `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` in `.env`).

## Quick start

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
cp .env.example .env
pytest
```

## Model providers

Configured via environment variables and switchable without code changes:
- `cortensor-portal` (`CORTENSOR_API_KEY`)
- `openrouter` (`OPENROUTER_API_KEY`, `OPENROUTER_MODEL`)
- `ollama` (local fallback, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`)
