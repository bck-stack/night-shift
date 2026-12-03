# Cortensor Night Shift — OpenMinion Field Report

- **OpenMinion version tested**: `0.1.24` (initial baseline) -> upgraded to `0.1.25` (`uv venv --python 3.12`, CPython `3.12.13`, Windows 11)
- **Endurance baseline logged**:
  - Fault-injection suite (`runs/2026-12-02-faults`): `6/6` failure drills recovered (`0` unhandled crashes)
  - Bounded sample soak (`runs/sample-soak`, `61` events, `~37 min` active 5-minute collection cycles on `2026-12-02` plus later staged verifier test): `53/53` collector runs OK (`0` failures, `p50 = 684.09 ms`, `p95 = 964.53 ms`), `3` hourly health snapshots, `1` grounded morning digest (`drifts: []`), peak RSS `144.91 MB`, SQLite DB `2.12 MB`, restarts `0`. (A longer local run on the same day, kept as a local log and not committed: `60/60` OK, `p50 = 683.65 ms`, `p95 = 977.16 ms`.)
  - OpenRouter 20-turn benchmark: `20/20` grounded turns via `OPENROUTER_MODEL` (Gemini 2.5 Flash-Lite), `155,377` total tokens, `60` internal LLM calls (`3` per turn), `avg_latency_ms = 3684.62`, `p95_latency_ms = 4913.2`.
  - *7-day continuous run section*: scheduled for always-on Linux VM (`e2-micro`, `MemoryMax=700M`); measured in OpenMinion's long-horizon certification shape (`night-shift cert-report`) and appended once the multi-day log completes.

## 0.1.24 -> 0.1.25 Differences We Observed

Upgraded `openminion` from `0.1.24` to `0.1.25` on `2026-12-03` and re-ran the full test suite (`125` tests) and CLI probes:

1. **New CLI surfaces (`schedule`, `autonomy --unattended`, `memory blocks`)**: `0.1.25` adds `openminion schedule create` (`--every-ms` / `--cron` / `--tz`) and `openminion autonomy start --unattended`. Probing `APIRuntime.scheduler_readiness()` in `single-process` mode still returns `{"state": "unreachable", "hosted_by": "daemon", "reason": "daemon_unreachable"}`, so `night-shift supervise` remains the lightweight daemonless process loop for Windows and `1 GB` Linux VMs while reporting native `scheduler_readiness`.
2. **Memory continuity (`RuntimeMemoryAssembly`)**: `MemoryService.list()` and `upsert_record()` work cleanly in-process without the daemon; Night Shift now queries prior `fact:morning_report_*` records via `read_previous_memory_summary()` alongside deterministic SQLite day-over-day deltas.
3. **`openminion doctor --json` check matrix expanded (`27 -> 28` checks)**: In `single-process` mode, warnings tightened from `ok=19, warn=6, fail=2` (`0.1.24`) to `ok=23, warn=3, fail=2` (`0.1.25`). However, `supervision.daemon.primary` and `supervision.cron_scheduler.primary` still exit `1` in `single-process` mode, and bootstrap `INFO` log lines still precede the JSON payload.
4. **Backward compatibility**: All existing `Agent`, `APIRuntime`, `@tool`, `Handoff`, and `approval_callback` contracts passed without code changes.

## 0.1.25 Operations Lifecycle Field Report

Tested all four operational audit/continuity features directly against installed `openminion==0.1.25` (CPython `3.12.13`, Windows 11):

### 1. Session Timeline (`openminion sessions timeline --json` & `build_timeline`)
- **Command run**: `openminion --home-root <root> --config <agents.json> sessions timeline --limit 50 --json morning-2026-12-03`
- **Version / Fixture**: `openminion==0.1.25` · [`fixtures/session_timeline_sample.json`](../fixtures/session_timeline_sample.json)
- **Observed output (abbreviated verbatim)**: `exit 0`, `"ok": true, "session_id": "morning-2026-12-03", "event_count": 11, "shown_count": 11` with chronological entries for `thread.decision`, `session.context.budget`, `memory.context.built`, `knowledge_graph.query.*`, `message.inbound`, `turn.outcome`, `memory.capture.result`, `policy_confirmation_prompt` (`kind: "approval"`, `status: "pending"`), and `run.completed`.
- **What worked**: Clean structured timeline in both CLI JSON and in-process `build_timeline` / `timeline_payload`, powering `"What the agent did last night"` on `docs/status/index.html`.
- **What broke / quirk**:
  1. Direct CLI invocation prints `INFO` module bootstrap lines on stdout/stderr before JSON when run without silencing, requiring `_extract_json_from_cli_output`.
  2. Real runtime turns emit `"run.completed"` + `"turn.outcome"` + `"policy_confirmation_prompt"` (`kind: "approval"`) rather than `"turn.completed"` alone, so timeline excerpt extractors must inspect `kind == "approval"` and `run.completed`.

### 2. Durable Approval History (`append_approval_event` & `list_pending_approvals`)
- **API / Store**: `openminion.modules.session.approval.append_approval_event` (`phase="requested"` / `"resolved"`) + `openminion.api.queries.sessions.list_pending_approvals` + `list_approval_events`
- **Observed output (verbatim)**: After `runtime_manager.kill_switch(grace_s=0.1)` and closing `APIRuntime`, rebooting a fresh `APIRuntime` returned `"count": 1`, `"status": "pending"`, `"expired": false`, `"live": false`, with canonical event `approval:<incident_id>:requested` preserved; resolving later appended `approval:<incident_id>:resolved` and dropped pending count to `0`.
- **What worked**: Approval requests and resolutions persist reliably in OpenMinion's SQLite `events` store across `kill_switch` and process restart.
- **What broke / quirk**:
  1. Calling `list_pending_approvals(..., session_id=None)` raises `ValueError` because `session_id` is strictly required, and `rt.sessions.list_sessions()` returns `SessionRecord` objects keyed by `.id` (not `.session_id`), so callers scanning all sessions must iterate `.id` per session.
  2. Creating session `approve-<id>` via `resolve_session(..., channel="night_shift", target=<id>)` before `Agent.run(..., session_id="approve-<id>")` triggers a session ownership error (`Session '...' belongs to target '...', not 'api-user'`) when `Agent.run` later runs with default `channel="console", target="api-user"`.

### 3. Memory Consolidation (`memctl stats --json` & `memctl consolidate --json`)
- **Commands run**:
  - `memctl --home-root <root> stats --json` -> `exit 0`: `{"scope": null, "active_record_count": 0, "soft_deleted_count": 0, "per_type": [], "supersession_chain_count": 0, "max_chain_depth": 0, "candidate_counts": {}}` (`memory.db` size measured at `151552` bytes).
  - `memctl --home-root <root> consolidate --session-id probe-session-1 --agent-id night-shift --target-scope agent:night-shift --force --json` -> `exit 1`: `{"applied": false, "reason_code": "NO_RECENT_ROLLOUT", "eligibility_reason_code": "NO_RECENT_ROLLOUT", ..., "target_scope": "agent:night-shift", "manual_marker": "in-memory", "maintenance_path": "unchanged"}`
- **What worked**: Clean JSON telemetry from `stats --json` and `consolidate --json` plus exact `.openminion/memory/memory.db` byte accounting before and after each daily cycle.
- **What broke / quirk**:
  1. `memctl --home-root <root> consolidate` calls `load_cli_config()` without forwarding `--home-root`, so without `OPENROUTER_API_KEY` exported in env it exits `2` (`Error: consolidation model unavailable: OpenRouter provider selected but API key is missing`) even when the workspace `.openminion/agents.json` configures the key/provider AND even when there are zero candidates.
  2. `memctl consolidate` exits `1` on `NO_RECENT_ROLLOUT` (idle day with no proposed rollout candidates) rather than exiting `0` with a no-op JSON status, and `--target-scope` rejects anything other than exact `agent:<agent_id>` (`exit 2`).

### 4. Kill-Switch Audit (`RuntimeManager.kill_switch` & `ControlPlaneAuditLog`)
- **Command run**: `night-shift fault-inject --date 2026-12-03-faults`
- **Observed output (verbatim)**: `RuntimeManager.kill_switch(grace_s=0.1)` recorded canonical `AuditEvent(kind='intervention_issued', actor_ref='runtime.manager', target_ref='runtime:manager', trace_id='runtime:manager:kill', session_id='runtime:manager', policy_ref='kill_switch', immutable=True, aggregate=True)` (`audit_event_id: "4e642bce555d49d8865f0d4357c5d7ee"`), readable after fresh `APIRuntime` restart via `runtime.durable_audit_log.iter_records()`.
- **What worked**: Immediate synchronous persistence into `ControlPlaneAuditLog` surviving shutdown and reboot, alongside JSONL lifecycle telemetry (`runtime.manager.kill`, `component.crashed`).

## Building Blocks Tested

| Building Block | How We Used It | Worked? | Evidence Link |
| --- | --- | --- | --- |
| `openminion.tools.tool` (`@tool`) & `dangerous=True` | Registered collector, baseline query, and approval-gated `publish_incident_note` tools in `agent.py` & `incidents.py` | Yes | [`src/night_shift/incidents.py`](../src/night_shift/incidents.py) |
| `Agent` + `APIRuntime` (`run_with_details`) | Executed grounded morning digest generation and live model-backed probes against OpenAI-compatible endpoints | Yes (with caveats on token multiplier) | [`src/night_shift/agent.py`](../src/night_shift/agent.py) |
| Sessions & `process_mode="single-process"` | Managed explicit per-workflow session IDs (smoke-test, report and incident sessions) | Yes after overriding default `daemon` target | [`src/night_shift/config.py`](../src/night_shift/config.py) |
| Memory (`resolve_memory_assembly`) | Stored qualitative digest/incident notes alongside SQLite numeric time-series | Partial (200-fact cap requires SQLite split) | [`src/night_shift/agent.py`](../src/night_shift/agent.py) |
| Approvals (`approval_callback`) & TTL | Gated incident publication (`dangerous=True`) behind human confirmation with deterministic TTL expiration | Yes (`6/6` drills including `expired_approval`) | [`src/night_shift/incidents.py`](../src/night_shift/incidents.py) |
| Delegation (`Handoff`) | Routed threshold breaches from monitor agent to specialized `investigator` agent | Yes | [`src/night_shift/incidents.py`](../src/night_shift/incidents.py) |
| `openminion doctor --json` | Polled host & supervision health inside `diagnostics.py` and `supervise` loop | Partial (clean JSON requires stripping INFO prefix; 2 daemon failures in single-process) | [`src/night_shift/diagnostics.py`](../src/night_shift/diagnostics.py) |

## What We Learned

1. **Split numerical metrics from LLM memory**: Storing 15-minute polling series in SQLite (`storage.py`) while keeping qualitative summaries in OpenMinion memory prevents hitting the `memory_max_facts=200` cap on multi-day runs and lets `grounding.py` verify every digest number deterministically against exact SQLite baselines.
2. **Expect 3x–4x hidden LLM calls per `Agent.run`**: A single trivial CLI turn (a one-line echo prompt) issued `3` LLM calls (`entry`, `freshness_classify`, `reflect`) consuming `5,976` total tokens (`4,048` input tokens in the first smoke test via local Ollama `qwen2.5-coder:7b`). Over a 7-day unattended schedule, high-frequency agent calls would burn rate limits or quota quickly — running deterministic collection in Python and reserving `Agent` turns for digests and anomaly triage keeps latency and cost bounded.
3. **Avoid monolithic dashboard historical endpoints**: `db-be-mainnet1.cortensor.network/network-stats` returns `38 MB` per request. Switching to compact endpoints (`/active-nodes-count`, `/active-nodes-stats`, `/all-node-version-summary`) kept RSS flat around `138–145 MB` across `60` live collection cycles.
4. **Windows SQLite context managers leak file handles**: Using `with sqlite3.connect(...)` commits transactions without closing connections on Windows, causing file lock contention during rapid tests; explicit `@contextlib.contextmanager` closing resolved all Windows locking issues.

## Bugs Found

Each item below lists what we saw; issues are filed upstream after a duplicate check, and links are added here once filed:

1. **`supervision.daemon.primary` & `supervision.cron_scheduler.primary` fail out of the box (`stale_heartbeat_failed`)**: Running `openminion doctor --json` on a freshly initialized project reports `returncode=1` (`fail: 2, ok: 19, warn: 6`) when external daemon processes are not launched manually.
2. **Default `openminion run` session ownership mismatch**: Invoking `openminion run` without `--session` failed with `Session 'cli-run' belongs to target 'api-user', not 'cli-user'`. Passing explicit per-command session IDs avoids the collision.
3. **`--demo` flag did not override configured provider**: Running `openminion --demo run ...` still routed requests to the configured `ollama` provider instead of switching cleanly to demo mode.
4. **`openminion doctor --json` pollutes stdout before JSON**: Informational log lines (`INFO ...`) are printed ahead of the `{...}` JSON payload on stdout, requiring parsers to locate the opening brace rather than passing stdout straight to `json.loads()`.
5. **High context & multi-call overhead on short prompts**: Simple `Agent.run` turns expand into `3–4` internal requests (`freshness_classify`, `entry`, `reflect`) totaling `4,048–5,859` input tokens even when `--no-context` is passed.
