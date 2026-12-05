# Status: Cortensor Night Shift

**Updated:** 2026-12-04

## Current Status
- PyClaw (`openminion==0.1.25`) autonomous monitor, reporter, verifier subagent, and node-watch bot running its 7-day unattended run on a Debian 12 `e2-micro` VM (3 Dec 08:02 to 10 Dec 08:02 UTC); as of 4 Dec 16:41 UTC: 846 collections, 1 failed, 2 morning reports delivered, 0 unplanned process restarts
- Automated test suite: `pytest -v` (175 unit/integration tests covering collectors, grounding, anomalies, approvals, supervisor recovery, verifier subagent, fallback chain, `/watch`, and static status page)
- Real OpenRouter 20-turn benchmark, grounded morning report, fault-injection drills (`6/6`), and ~37-minute sample soak (`61` events) archived under `runs/sample-soak/` and `runs/openrouter-20-turns/`
- Systemd unit (`deploy/night-shift.service`, `MemoryMax=700M`) and idempotent setup (`deploy/setup-vm.sh`) running on the host
- Portal inference: live since 4 Dec 2026 23:11 UTC as a side-by-side run on every morning report (`gemma4`); OpenRouter drafts the posted report because Portal latency (39–49 s for a short report) does not yet fit the 90 s turn limit
