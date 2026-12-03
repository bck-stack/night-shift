# Evidence & Reliability Matrix (`docs/EVIDENCE.md`)

Every claim in `README.md` and `docs/FIELD-REPORT.md` maps directly to a committed file, reproducible CLI command, or automated test in this repository.

## 1. Claim -> Evidence Index

| Claim | Source / Code | Proof Artifact / Command |
| --- | --- | --- |
| Live telemetry from Explorer, Dashboard backend, Portal `/health` | `src/night_shift/collectors.py` | `fixtures/*.json`, `night-shift collect` |
| Phone-friendly Telegram morning report (`5-8` lines + yesterday diff + incidents) | `src/night_shift/agent.py` | `docs/sample-report.md`, `tests/test_reliability_deep.py::test_phone_report_format_and_telegram_splitting` |
| Real OpenRouter Gemini 2.5 Flash-Lite 20-turn execution | `scripts/run_openrouter_20_turns.py` | `runs/sample-soak/`, `scripts/run_openrouter_20_turns.py` |
| Dual verification (SQLite numeric check + PyClaw Verifier subagent; staged ungrounded test) | `src/night_shift/grounding.py`, `src/night_shift/agent.py` | `runs/sample-soak/verifier_correction_example.json`, `tests/test_reliability_deep.py::test_verifier_subagent_corrects_and_blocks_and_portal_compares` |
| Multi-provider fallback chain + Portal side-by-side comparison | `src/night_shift/config.py`, `src/night_shift/agent.py` | `tests/test_watch_and_matrix.py::test_config_priority_fallback_chain_and_trust_probe`, `tests/test_watch_and_matrix.py::test_fallback_chain_switches_when_primary_provider_fails` |
| Anomaly detection + `Handoff` + TTL approval gate | `src/night_shift/incidents.py` | `tests/test_m3_incidents.py`, `tests/test_reliability_deep.py::test_approval_gate_outcomes` |
| 6 fault-injection drills (model outage, network drop, mid-turn restart, disk warn, malformed JSON, expired approval) | `src/night_shift/endurance.py` | `night-shift fault-inject`, `runs/sample-soak/faults_summary.json` |
| Sample soak archive (`61` events, `~37` min active collection, forced kill + resume) | `src/night_shift/endurance.py`, `deploy/` | `runs/sample-soak/summary.json`, `runs/sample-soak/forced_kill_resume.json`, `night-shift replay runs/sample-soak` |
| 7-day Linux VM supervisor (`MemoryMax=700M`, daily rotation, disk pruning, backoff, heartbeat, resume) | `src/night_shift/endurance.py`, `deploy/` | `deploy/night-shift.service`, `deploy/setup-vm.sh`, `tests/test_reliability_deep.py::test_supervisor_recovers_after_simulated_network_drop` |
| Per-node operator watch (`/watch`, `/unwatch`, `/status`) backed by live `/all-node-version-summary` + `/leaderboard` | `src/night_shift/watch.py`, `src/night_shift/storage.py` | `docs/SOURCES.md`, `tests/test_watch_and_matrix.py::test_watch_commands_rate_limit_unwatch_and_alerts` |
| Public static status page (`docs/status/index.html`) | `src/night_shift/status_page.py` | `night-shift status-page --out docs/status`, `docs/status/index.html` |
| Cortensor Corgent/Bardiel trust-layer availability check | `src/night_shift/agent.py::probe_cortensor_trust_layer` | `night-shift trust-probe` |
| Automated unit/integration tests in CI (`openminion==0.1.25`) | `.github/workflows/ci.yml`, `tests/*.py` | `pytest -v` (`125 passed`) |

## 2. Error, Incomplete Work, and Unexpected Result Handling

| Failure Scenario | Runtime Behavior | Verified Test & Log Excerpt |
| --- | --- | --- |
| **Partial collector failure** (e.g. Explorer down, Dashboard up) | `_run_single` catches HTTP >= 400 and `httpx.HTTPError`, logs `ok=false` snapshot to SQLite, and continues remaining collectors. Multi-collector (`>=2`) outage triggers an `AnomalySignal`. | `tests/test_collectors.py::test_collectors_isolate_malformed_and_http_errors`, `events.jsonl` (`"event_type": "collect", "ok": false, "error": "http_502"`) |
| **Model timeout or outage mid-report** | `generate_morning_report(..., use_fallback_chain=True)` records failure telemetry (`timeout`/`error`), cycles to the backup provider (`openrouter` fallback -> `ollama` -> deterministic grounded formatter), and never crashes the supervisor loop. | `tests/test_watch_and_matrix.py::test_fallback_chain_switches_when_primary_provider_fails`, `fault_injection` (`model_endpoint_outage` recovered in 3 attempts) |
| **Approval never answered or raises callback exception** | Pending incident notes carry an explicit UTC `expires_at`; past deadline `expire_stale_incidents` transitions status to `expired` with `published=false`. Exceptions inside `approval_callback` transition cleanly to `rejected`. | `tests/test_m3_incidents.py::test_incident_expiry_blocks_publication`, `tests/test_reliability_deep.py::test_approval_gate_outcomes` |
| **Upstream JSON schema change or corrupt body** | Collector parsers validate field types explicitly and record `malformed_json` / `parse_error` while preserving last good SQLite metrics and baselines. | `tests/test_reliability_deep.py::test_collector_parsers_reject_schema_drift`, `fault_injection` (`malformed_upstream_json`) |
| **Process kill / network drop during supervisor soak** | Atomic `runs/heartbeat.json` and `runs/supervisor_state.json` preserve cycle counts and last report date; exponential backoff (`5s..300s`) prevents tight error spin and resumes cleanly on recovery. | `tests/test_reliability_deep.py::test_supervisor_recovers_after_simulated_network_drop`, `runs/sample-soak/forced_kill_resume.json` |
