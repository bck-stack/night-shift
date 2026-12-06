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
2. **Memory continuity (`RuntimeMemoryAssembly`)**: `MemoryService.write_record()` and `MemoryService.list()` work in-process without the daemon. `write_record` requires a `scope` and `list` takes a `ListQueryOptions` (the same in 0.1.24 and 0.1.25); Night Shift writes each morning note to `agent:night-shift` and reads the newest `fact:morning_report_*` back as a continuity hint next to the deterministic SQLite deltas (see item 11 below for how we got this wrong at first).
3. **`openminion doctor --json` is clean in `single-process` mode on `0.1.25`**: `0.1.24` reported `ok=19, warn=6, fail=2` (the two daemon supervision checks failed without a running daemon). On `0.1.25` the same `single-process` config returns exit `0` with `ok=22–23, warn=3, fail=0` (re-checked 3 Dec on Windows, and logged every hour on the Linux VM as `hourly_health.doctor_counts`). Bootstrap `INFO` logs go to stderr; stdout carries only the JSON (see upstream #882).
4. **Backward compatibility**: All existing `Agent`, `APIRuntime`, `@tool`, `Handoff`, and `approval_callback` contracts passed without code changes.

## 0.1.25 Operations Lifecycle Field Report

Tested all four operational audit/continuity features directly against installed `openminion==0.1.25` (CPython `3.12.13`, Windows 11):

### 1. Session Timeline (`openminion sessions timeline --json` & `build_timeline`)
- **Command run**: `openminion --home-root <root> --config <agents.json> sessions timeline --limit 50 --json morning-2026-12-03`
- **Version / Fixture**: `openminion==0.1.25` · [`fixtures/session_timeline_sample.json`](../fixtures/session_timeline_sample.json)
- **Observed output (abbreviated verbatim)**: `exit 0`, `"ok": true, "session_id": "morning-2026-12-03", "event_count": 11, "shown_count": 11` with chronological entries for `thread.decision`, `session.context.budget`, `memory.context.built`, `knowledge_graph.query.*`, `message.inbound`, `turn.outcome`, `memory.capture.result`, `policy_confirmation_prompt` (`kind: "approval"`, `status: "pending"`), and `run.completed`.
- **What worked**: Clean structured timeline in both CLI JSON and in-process `build_timeline` / `timeline_payload`, powering `"What the agent did last night"` on the public status page.
- **What broke / quirk**:
  1. Bootstrap `INFO` lines are written to stderr (stdout is clean JSON on `0.1.25`); Night Shift still parses defensively (`_extract_json_from_cli_output`) because the CLI is invoked with combined output in some wrappers.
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
  1. `--home-root` is honoured (the configured model is resolved from the workspace config). But `consolidate` builds the LLM handle *before* checking eligibility, so when the provider key lives only in the environment and is not exported (cron, systemd without `EnvironmentFile`), it exits `2` (`consolidation model unavailable: … API key is missing`) even when there is nothing to consolidate.
  2. By design (`consolidation_cli.py`: exit `0` only for `OK` / `ALREADY_CONSOLIDATED`), an idle day returns exit `1` with `reason_code: NO_RECENT_ROLLOUT`. Wrappers must read the JSON, not the exit code; Night Shift records `NO_RECENT_ROLLOUT` as a no-op. `--target-scope` accepts only `agent:<agent_id>` (exit `2` otherwise).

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
| Memory (`resolve_memory_assembly`, `write_record`, `list`) | Stores each delivered morning report as a fact in the `agent:night-shift` scope and reads the newest one back as a continuity hint; numeric series stay in SQLite | Yes from 4 Dec (the first two VM mornings failed on our call signatures, item 11); 200-fact cap is why numbers stay in SQLite | [`src/night_shift/agent.py`](../src/night_shift/agent.py) |
| Approvals (`approval_callback`) & TTL | Gated incident publication (`dangerous=True`) behind human confirmation with deterministic TTL expiration | Yes (`6/6` drills including `expired_approval`) | [`src/night_shift/incidents.py`](../src/night_shift/incidents.py) |
| Delegation (`Handoff`) | Routed threshold breaches from monitor agent to specialized `investigator` agent | Yes | [`src/night_shift/incidents.py`](../src/night_shift/incidents.py) |
| `openminion doctor --json` | Polled host & supervision health inside `diagnostics.py` and `supervise` loop | Partial (clean JSON requires stripping INFO prefix; 2 daemon failures in single-process) | [`src/night_shift/diagnostics.py`](../src/night_shift/diagnostics.py) |

## What We Learned

1. **Split numerical metrics from LLM memory**: Storing 15-minute polling series in SQLite (`storage.py`) while keeping qualitative summaries in OpenMinion memory prevents hitting the `memory_max_facts=200` cap on multi-day runs and lets `grounding.py` verify every digest number deterministically against exact SQLite baselines.
2. **Expect 3x–4x hidden LLM calls per `Agent.run`**: A single trivial CLI turn (a one-line echo prompt) issued `3` LLM calls (`entry`, `freshness_classify`, `reflect`) consuming `5,976` total tokens (`4,048` input tokens in the first smoke test via local Ollama `qwen2.5-coder:7b`). Over a 7-day unattended schedule, high-frequency agent calls would burn rate limits or quota quickly — running deterministic collection in Python and reserving `Agent` turns for digests and anomaly triage keeps latency and cost bounded.
3. **Avoid monolithic dashboard historical endpoints**: `db-be-mainnet1.cortensor.network/network-stats` returns `38 MB` per request. Switching to compact endpoints (`/active-nodes-count`, `/active-nodes-stats`, `/all-node-version-summary`) kept RSS flat around `138–145 MB` across `60` live collection cycles.
4. **Windows SQLite context managers leak file handles**: Using `with sqlite3.connect(...)` commits transactions without closing connections on Windows, causing file lock contention during rapid tests; explicit `@contextlib.contextmanager` closing resolved all Windows locking issues.
5. **Public endpoints have short slow spells; plan for them.** On 4 Dec at 16:02 UTC the explorer (`/api/v2/stats` 5.9 s, `/api/v2/blocks` over 15 s, against medians of 345 ms and 86 ms) and the dashboard backend (up to 31.5 s) slowed down together for about a minute while the Portal answered normally, then everything recovered by the next 15-minute cycle. One retry on transport errors, with the first error still recorded, keeps a monitor honest without turning a one-minute blip into a missing data point.

### Product feedback for OpenMinion and Cortensor (most useful first)

1. **Let `single-process` runtimes schedule.** `APIRuntime.scheduler_readiness()` reports `daemon_unreachable` without the daemon, so `openminion schedule` is out of reach for a small always-on agent on a 1 GB VM; Night Shift had to write its own supervisor loop. An in-process scheduler (or a documented "run due jobs now" call) would remove that.
2. **Offer a lean turn mode.** A one-line `Agent.run` makes 3–4 internal model calls (`entry`, `freshness_classify`, `reflect`) with 4,048–5,859 input tokens, even with `--no-context` (20-turn benchmark, `runs/openrouter-20-turns/`). For scheduled agents a flag that skips classification and reflection would cut cost and latency by about two thirds.
3. **`memctl consolidate`: check eligibility before building the model, and exit `0` on a no-op.** The first part is [#969](https://github.com/openminion/openminion/issues/969) with fix [#982](https://github.com/openminion/openminion/pull/982); the second would let cron and systemd treat `NO_RECENT_ROLLOUT` as success.
4. **Approvals across sessions.** `list_pending_approvals` requires a `session_id`, and `SessionRecord` exposes `.id` rather than `.session_id`; an operator view of every pending approval needs a loop over all sessions. A `session_id=None` mode would help.
5. **Session ownership errors could say how to fix them.** Reusing a session id from another channel/target fails with `Session '…' belongs to target '…', not 'api-user'`; a hint about passing the same `channel`/`target` to `Agent.run` would save time.
6. **Task entry: say which rule failed** (see [#719](https://github.com/openminion/openminion/issues/719)). The entry clarification "could not safely update the task conditions" hides three different rules we hit in production (a quoted condition over 1,024 characters, more than one `task_update` when the model calls tools in parallel even though the field is added to every tool, and a date word read as an exact-date requirement). Logging the validation message with `brain.task_context.rejected` and documenting the 1,024-character quote cap would have saved two days of a silent verifier.
7. **`--demo` behaviour:** [#968](https://github.com/openminion/openminion/issues/968), help text fix [#983](https://github.com/openminion/openminion/pull/983).
8. **Cortensor explorer and dashboard backend:** both slowed down together for about a minute on 4 Dec (explorer 5.9 s and >15 s, dashboard up to 31.5 s against sub-second medians) while the Portal stayed fast; the dashboard's `/network-stats` returns 38 MB per call, and the public `/validate` endpoints return 404 without auth. A small public health endpoint for the explorer and dashboard, and compact history endpoints, would make community monitors cheaper and more accurate.

## Bugs Found

Every item was re-checked on `openminion==0.1.25` on 3 Dec 2026 against the current upstream code, checked for duplicates, and filed upstream with a reproduction and a proposed fix. A maintainer confirmed both the same day and asked for the smallest fix; both fixes are open as pull requests against `dev`.

1. **`--demo` is ignored by `openminion run`** ([openminion#968](https://github.com/openminion/openminion/issues/968)): the global flag is documented as "Use the built-in demo provider without external credentials", but only the interactive onboarding route reads it (`cli/commands/interactive.py`). `openminion --demo run "Reply with OK"` with an existing config still calls the configured provider (verified with `ollama` pointed at a closed port: `PROVIDER_ERROR … ollama request failed`, exit `2`). The maintainer chose to keep runtime behaviour and correct the guidance; fix: [openminion#983](https://github.com/openminion/openminion/pull/983) (help text and getting-started guide describe the bare-launch-only behaviour, with tests that read the real parser help and run `--demo run` through the real entry point).
2. **`memctl consolidate` needs a working model even when there is nothing to do** ([openminion#969](https://github.com/openminion/openminion/issues/969)): the LLM handle is built before the eligibility check, so an idle store fails with exit `2` when the provider key is not in the process environment (see section 3 above). Fix: [openminion#982](https://github.com/openminion/openminion/pull/982) — the command asks the existing eligibility checker first and builds the model handle only for admitted work; 9 new tests cover idle no-key, eligible no-key refusal, `--force`, scope, store errors and handle cleanup.

## Found In Our Own Code On The First VM Morning (3 Dec 2026)

The first unattended 09:00 UTC report on the Linux VM was delivered to Telegram, and Sentry raised one issue within the same minute. Reading the run log showed three faults in Night Shift itself, all fixed the same day with tests:

1. **`memctl` not found under systemd** (`restart: cycle_exception: FileNotFoundError … 'memctl'`, Sentry level `error`): the lookup used `Path(sys.executable).resolve()`. On Linux a venv's `python` is a symlink to `/usr/bin/python3`, so the search left the venv, and the unit's `PATH` does not include `.venv/bin`. It worked on Windows, where the venv interpreter is a copy. The lookup now checks the venv's own script folder first, and a failing maintenance step is logged as `memory_consolidate ok=false` instead of restarting the monitoring loop.
2. **A verifier reply without a verdict was counted as approval**: the subagent answered `"I could not safely update the task conditions. Please restate the current task…"` and the fallback branch recorded `verdict: "approved"`. Such replies are now `verdict: "unparsed"` (reported to Sentry as a warning).
3. **The model draft drifted from the report layout** (raw labels such as `Average Block Time: 6784ms`, no title or bullets). Model text is now sent only when the verifier explicitly approved or corrected it, every number is grounded, and the fixed layout check passes; otherwise the deterministic report built from the same stored numbers is sent, and `template_used_because` records why.

### Found in a full code read the same evening (3 Dec 2026)

None of these had happened on the VM yet (no incidents had been drafted), but each would have hit the 7-day run; all are fixed with tests:

4. **A blocked draft meant no report at all.** When the verifier answered `BLOCKED`, the model draft was correctly replaced by the deterministic report, but the send check still looked at the verdict, so nothing reached Telegram that morning. The verdict now gates only model-written text.
5. **The verifier prompt hid only two hard-coded dates.** Dates in the draft are now masked with the same pattern the grounding check uses, so the verifier never judges the title's digits.
6. **An incident day could block the morning report.** The incident line quoted the incident summary (for example a block-time threshold), whose numbers were not in the grounding allow-list, so even the deterministic report would have failed grounding on exactly the day it mattered. The line now counts incidents from the last 24 hours (they leave the approval queue after an hour, so "open" incidents were almost never counted) and the summary's own figures, which Night Shift computed from stored values, are added to the allow-list.
7. **A lasting anomaly would draft an incident every 15 minutes.** The supervisor now skips a metric that already has an incident from the last 6 hours.
8. **`/watch` would re-alert every tick for a stale node.** Alerts were de-duplicated by their full text, and the stale alert's text includes the minutes since the last report, so it changed every cycle. Alerts are now compared by kind.

### Found in the second day's report and logs (4 Dec 2026)

9. **"Since yesterday" compared the wrong moments.** The 4 Dec report said the network had "1 more active node", but both the 3 Dec and the 4 Dec report showed 19. The comparison took the last reading before midnight (18 at 23:55 UTC) instead of the reading the previous report used (19 at 09:02 UTC), so the node, transaction and block deltas all mixed two different windows. The comparison now uses the values stored at the previous report's time (or 24 hours earlier when there is no previous report) and compares timestamps as instants, so `...Z` and `...+00:00` readings are treated alike. The 3 Dec "Baseline day" line was correct: the VM's first reading was at 06:37 UTC that day.
10. **One slow answer counted as a failed collection.** In the 16:02 UTC cycle the explorer took 5.9 s for `/api/v2/stats` (median 345 ms over 138 cycles) and did not answer `/api/v2/blocks` within the 15 s timeout (median 86 ms, 99th percentile 404 ms); the dashboard backend was slow in the same minute (4.8 s and 31.5 s against medians around 400 ms), while the Portal health check answered in 193 ms. The next cycle was normal everywhere. A timeout, refused connection or dropped connection now gets one retry after 2 s. The first error is kept: it goes to the run log as `transient_error`, is counted as `recovered_after_retry` and is reported as a warning. If both tries fail, the collection is still recorded as failed and reported as an error.

11. **Memory notes were never written.** Sentry showed `TypeError: write_record() missing 1 required keyword-only argument: 'scope'` after the 4 Dec report. Our calls never matched OpenMinion's memory API (checked against both 0.1.24 and 0.1.25): `write_record` needs a `scope`, and `list` takes a `ListQueryOptions` (our `list(record_type=..., limit=...)` raised as well), so every write and read since the first VM morning failed. The report itself was unaffected because the SQLite deltas carry the numbers. Our unit test had passed because it used a fake service with our own wrong signature; it now runs against OpenMinion's real `MemoryService` in a temporary home.
12. **Telegram failures without an exception were silent.** `getUpdates` and `sendMessage` returned quietly on an HTTP error status or an API refusal, and a morning report that did not reach the channel was logged as `delivered: false` without an alert. Both functions now report such failures, and an undelivered report is an error. `getUpdates` (safe to repeat) gets one retry on a transport error; `sendMessage` is retried only when no connection was made, since after that a retry could post the report twice.
13. **Error reports carried the bot token.** httpx logs every request URL at INFO, Telegram puts the bot token in the URL path, and Sentry attaches recent log lines to each event, so 7 of 14 Night Shift events held the token. Events are now scrubbed by secret value and by token pattern before they leave the process, frame variables are not sent, and httpx URL logging is at WARNING.

### Found in the third day's report and logs (5 Dec 2026)

14. **A report line could carry the wrong metric.** The 4 Dec model draft wrote the latest block height (`3,150,413`) on the `Chain: ... blocks` line, which shows total blocks (`3,148,918` at the same minute). Both numbers were stored, so the "every number is grounded" scan passed; the 5 Dec report then said `blocks +18742`, correct for total blocks but not against the number readers had seen. Each fixed line is now bound to its own metric (`Chain` to total blocks and transactions today, `Nodes` to active and registered nodes); a draft whose line carries another metric falls back to the deterministic report.
15. **The verifier sometimes never ran the audit.** On 3 and 5 Dec the verifier subagent replied "I could not safely update the task conditions. Please restate the current task and its required conditions." That is OpenMinion's task-entry clarification (`invalid_task_context_update`, `modules/brain/loop/context/task_entry.py`). Night Shift counted it as `unparsed` and correctly sent the deterministic report, but the reply says nothing about the draft. On 5 Dec we added a second attempt in a fresh session; that guess was wrong, see item 17.
16. **A no-op maintenance day reopened an error-report issue every morning.** Daily `memctl consolidate` results were sent to Sentry as info events, so `NO_RECENT_ROLLOUT` (nothing to merge) regressed the same issue each day. A cycle that ran is now kept in the run log and on the status page only; a failed cycle is still reported.

### Found in the fourth day's report and logs (6 Dec 2026)

17. **The verifier had not audited a single report since 5 Dec, and the fresh-session retry never helped.** OpenMinion's telemetry (`brain.task_context.rejected`, reason `invalid_or_missing_update`) showed the same rejection in both attempts on 5 and 6 Dec, while 4 Dec still passed. We reproduced it locally with the VM's real stored metrics and wrapped `resolve_entry_task_update` to print the exception: `ValidationError ... set_conditions.1.quote: String should have at most 1024 characters`. The entry model turned the request into a task update and quoted the inline metrics JSON as one of its conditions; each quoted condition is capped at 1024 characters, and on 5 Dec the stored metrics grew past that. Moving the draft and the numbers behind a read-only tool fixed the entry, and showed two more entry rules: one `task_update` per entry response, while the entry adds that field to every tool (two tools called in parallel were rejected with `Exactly one task_update is allowed per entry response`), and the freshness classifier treats the word "today's" in a request as a need for exact-date evidence (`Missing exact-date evidence for an exact-date freshness answer`). The verifier now gets a one-line request and a single tool, `get_audit_inputs`, that returns the draft with the stored metrics and baselines. With the same real data: before, 0 of 4 runs reached the audit; after, 4 of 4 did (3 approved, 1 blocked, which sends the deterministic report). A correction that is itself ungrounded is now recorded as `blocked` instead of `unparsed`. Upstream, this family of entry rejections is tracked in [openminion#719](https://github.com/openminion/openminion/issues/719) (with [#895](https://github.com/openminion/openminion/issues/895) and [#870](https://github.com/openminion/openminion/issues/870)); the maintainer keeps the validation strict and asks callers to meet the quote contract, which is what the one-line request does, so we added our production numbers to the record instead of opening a duplicate.

### Cortensor Portal, measured before switching it on (4 Dec 2026, ~23:05 UTC)

A Portal key arrived on the evening of 4 Dec. Before changing the running agent we measured the Portal models on a report-sized prompt (6-line report from fixed numbers, `max_tokens` 250): `gemma4` answered in 39.0 s, `oss-20b` in 48.6 s, and `qwen` had not answered after 150 s. A full local report run with Portal as the primary provider (`oss-20b`, real prompt of ~4,300 characters) did not finish its draft or its verifier turn inside the 90 s turn limit, so the grounded deterministic report would have gone out instead of a model-written one. We therefore kept OpenRouter as the drafting provider and added Portal as a side-by-side run on every report (`PORTAL_COMPARE_INTERVAL=1`, model `gemma4`): the channel keeps its model-written report, and each morning adds one real Portal latency and grounding measurement to the log.

### Process starts on the VM (all planned)

Every start is a `supervisor_start` event in `runs/<date>/events.jsonl`; since 6 Dec it also says whether the previous run stopped cleanly (`previous_exit`), and only a start after an unrecorded exit is reported as a problem. The only automatic restart by systemd was the deliberate `kill -9` test; its counter (`NRestarts`) has read `0` after every deploy since.

| UTC | Why |
|---|---|
| 3 Dec 06:37, 06:39 | First start; a 10-second `kill -9` test confirmed systemd brings it back |
| 3 Dec 07:30 | Deploy of the 0.1.25 features (session timeline, durable approvals, daily `memctl`, kill-switch audit) |
| 3 Dec 08:02 | Deploy with error reporting enabled (start of the 7-day window) |
| 3 Dec 11:30 | Deploy of the first-morning fixes above (`memctl` lookup, `unparsed` verdict, report layout) |
| 3 Dec 21:25 | Deploy of the code-read fixes above (blocked draft, date masking, incident line, incident and `/watch` repeats) |
| 4 Dec 16:30 | Deploy of items 9 and 10 (report comparison window, collector retry) |
| 4 Dec 16:41 | Deploy of items 11 to 13 (memory signatures, Telegram failures, error-report scrubbing) |
| 4 Dec 23:11 | Cortensor Portal key added. OpenRouter keeps drafting the report; every morning report now also runs the same prompt on Portal (`gemma4`) side by side and logs its latency and grounding |
| 5 Dec 09:27 | Deploy of items 14 to 16 (metric bound to each report line, verifier retry after OpenMinion's task-entry clarification, routine `memctl` cycles kept out of error reporting) and of Portal timeouts recorded as measurements |
| 6 Dec 17:32 | Deploy of item 17 (verifier request and single audit tool) |
| 6 Dec 17:38 | Deploy of the error-report filter fix: the Portal comparison's own timeout line was still reported, because the SDK keeps the format string in `logentry.message` and the rendered line in `logentry.formatted` |
| 6 Dec 18:10 (two starts) | Deploy of the clean-stop record: `systemctl restart` sends SIGTERM, which the supervisor did not handle, so every planned restart looked like a crash and reopened the same error-report issue. The first start after the deploy still reads `previous_exit: unclean` (the old code never recorded a stop); the second, after a recorded SIGTERM stop, reads `clean` and sends nothing |

## Behaviours We Had To Design Around (not bugs)

- **Session ownership is per channel/target**: a session id first used through the Python API (`target=api-user`) cannot be reused by `openminion run` (`target=cli-user`) or by a session pre-created with another channel. Night Shift uses one session id per workflow (`report-<date>`, `incident-<id>`).
- **`list_pending_approvals` is per session**: it requires `session_id`; listing all pending approvals means iterating `runtime.sessions.list_sessions()` (records expose `.id`).
- **High context and multi-call overhead on short prompts**: a trivial `Agent.run` turn makes `3–4` internal calls (`freshness_classify`, `entry`, `reflect`) and `4,048–5,859` input tokens, even with `--no-context`. Night Shift therefore keeps routine collection in plain Python and reserves agent turns for digests and incidents.
