# Linux VM Deployment (Debian 12 e2-micro, 1 GB RAM)

Always-on systemd deployment for the 7-day Cortensor Night Shift unattended run.

## Host layout (defaults overridable via environment variables)

- User: `nightshift` (example; `setup-vm.sh` uses the current Linux user unless `NIGHT_SHIFT_USER` is set)
- Repository path: `/home/nightshift/night-shift`
- Python / uv: `~/.local/bin/uv` + `.venv` (Python 3.12)
- Secrets file: `/home/nightshift/night-shift/.env` (`chmod 600`)
- Systemd memory budget: `MemoryMax=700M` (leaves headroom on 969 MB RAM + swap VM)

## Setup steps (run by maintainer on host)

1. Pull latest verified commits:
   ```bash
   cd ~/night-shift && git pull origin main
   ```
2. Ensure `/home/nightshift/night-shift/.env` exists with `chmod 600 .env`.
3. Run the idempotent setup script:
   ```bash
   bash deploy/setup-vm.sh
   ```
4. Verify health & tests:
   ```bash
   .venv/bin/pytest -v
   .venv/bin/night-shift doctor
   sudo systemctl status night-shift.service
   journalctl -u night-shift.service -n 50 -f
   ```

## Public status page

`night-shift supervise --status-out docs/status` rewrites `docs/status/index.html` and `status.json` every hour. `night-shift-status.timer` then runs `deploy/publish-status.sh` at minute 7, which commits the page to the `gh-pages` branch; GitHub Pages serves it at https://bck-stack.github.io/night-shift/status/. The publisher uses its own repo-scoped deploy key through the ssh alias `github-status`:

```text
Host github-status
  HostName github.com
  IdentityFile ~/.ssh/ns_status
  IdentitiesOnly yes
```

## Unattended Guarantees

- **Error reporting (optional)**: with `SENTRY_DSN` in `.env`, every run-log entry that is not a plain success (failed collection, restart, incident draft, blocked or corrected report, failed health probe) and every unhandled exception is sent to Sentry (`src/night_shift/observability.py`). Without a DSN nothing is sent.

- **Daily log rotation**: `runs/YYYY-MM-DD/events.jsonl` rolls over automatically at UTC midnight.
- **Disk cap pruning**: oldest dated `runs/` folders beyond 200 MB are pruned automatically during hourly diagnostics while preserving `sample-soak/`, `openrouter-20-turns/`, and the active day.
- **Atomic heartbeat & resume**: `runs/heartbeat.json` and `runs/supervisor_state.json` persist across crashes and reboots via atomic `os.replace`.
- **Failure backoff**: consecutive upstream outages back off exponentially (`5s -> 10s -> 20s ... 300s`) without crashing the process.
