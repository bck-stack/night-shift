# Status: Cortensor Night Shift

**Updated:** 2026-12-03

## Current Status
- PyClaw (`openminion==0.1.25`) autonomous monitor, reporter, verifier subagent, and node-watch bot running its 7-day endurance run on a Debian 12 `e2-micro` VM since 2026-12-03 07:30 UTC
- Automated test suite: `pytest -v` (129 unit/integration tests covering collectors, grounding, anomalies, approvals, supervisor recovery, verifier subagent, fallback chain, `/watch`, and static status page)
- Real OpenRouter 20-turn benchmark, grounded morning report, fault-injection drills (`6/6`), and ~37-minute sample soak (`61` events) archived under `runs/sample-soak/` and `runs/openrouter-20-turns/`
- Systemd unit (`deploy/night-shift.service`, `MemoryMax=700M`) and idempotent setup (`deploy/setup-vm.sh`) running on the host
- Portal inference: code & side-by-side comparison ready behind `CORTENSOR_API_KEY` (pending API key provisioning)
