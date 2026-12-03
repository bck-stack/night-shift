# Cortensor Night Shift — OpenMinion Field Report

- **OpenMinion version tested**: `0.1.24` (initial baseline) -> upgraded to `0.1.25` (`uv venv --python 3.12`, CPython `3.12.13`, Windows 11)
- **Endurance baseline logged**:
  - Fault-injection suite (`runs/2026-12-02-faults`): `6/6` failure drills recovered (`0` unhandled crashes)
  - Bounded sample soak (`runs/sample-soak`, `61` events, `~37 min` active 5-minute collection cycles on `2026-12-02` plus later staged verifier test): `53/53` collector runs OK (`0` failures, `p50 = 684.09 ms`, `p95 = 964.53 ms`), `3` hourly health snapshots, `1` grounded morning digest (`drifts: []`), peak RSS `144.91 MB`, SQLite DB `2.12 MB`, restarts `0`. (Full 60-cycle soak in `runs/2026-12-02`: `60/60` OK, `p50 = 683.65 ms`, `p95 = 977.16 ms`.)
  - OpenRouter 20-turn benchmark: `20/20` grounded turns via `OPENROUTER_MODEL` (Gemini 2.5 Flash-Lite), `155,377` total tokens, `60` internal LLM calls (`3` per turn), `avg_latency_ms = 3684.62`, `p95_latency_ms = 4913.2`.
  - *7-day continuous run section*: scheduled for always-on Linux VM (`e2-micro`, `MemoryMax=700M`); measured in OpenMinion's long-horizon certification shape (`night-shift cert-report`) and appended once the multi-day log completes.

## 0.1.24 -> 0.1.25 Differences We Observed

Upgraded `openminion` from `0.1.24` to `0.1.25` on `2026-12-03` and re-ran the full test suite (`125` tests) and CLI probes:

1. **New CLI surfaces (`schedule`, `autonomy --unattended`, `memory blocks`)**: `0.1.25` adds `openminion schedule create` (`--every-ms` / `--cron` / `--tz`) and `openminion autonomy start --unattended`. Probing `APIRuntime.scheduler_readiness()` in `single-process` mode still returns `{"state": "unreachable", "hosted_by": "daemon", "reason": "daemon_unreachable"}`, so `night-shift supervise` remains the lightweight daemonless process loop for Windows and `1 GB` Linux VMs while reporting native `scheduler_readiness`.
2. **Memory continuity (`RuntimeMemoryAssembly`)**: `MemoryService.list()` and `upsert_record()` work cleanly in-process without the daemon; Night Shift now queries prior `fact:morning_report_*` records via `read_previous_memory_summary()` alongside deterministic SQLite day-over-day deltas.
3. **`openminion doctor --json` check matrix expanded (`27 -> 28` checks)**: In `single-process` mode, warnings tightened from `ok=19, warn=6, fail=2` (`0.1.24`) to `ok=23, warn=3, fail=2` (`0.1.25`). However, `supervision.daemon.primary` and `supervision.cron_scheduler.primary` still exit `1` in `single-process` mode, and bootstrap `INFO` log lines still precede the JSON payload.
4. **Backward compatibility**: All existing `Agent`, `APIRuntime`, `@tool`, `Handoff`, and `approval_callback` contracts passed without code changes.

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
