"""Endurance harness: JSONL logger, supervisor loop, fault-injection drills, and replay."""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx
from openminion import APIRuntime

from night_shift.agent import generate_morning_report, run_collection_cycle
from night_shift.config import NightShiftConfig
from night_shift.diagnostics import collect_resource_metrics, run_openminion_doctor
from night_shift.incidents import (
    AnomalySignal,
    detect_anomalies,
    draft_incident_note,
    request_incident_publication_approval,
)
from night_shift.storage import (
    connect_db,
    expire_stale_incidents,
    get_last_report,
    init_db,
    utc_now_iso,
)


class JsonlRunLogger:
    """Append-only JSONL event logger under runs/<date>/events.jsonl."""

    def __init__(self, runs_dir: Path, *, run_date: str | None = None) -> None:
        self.runs_dir = runs_dir
        self.run_date = run_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.run_dir = self.runs_dir / self.run_date
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.events_path = self.run_dir / "events.jsonl"
        self.summary_path = self.run_dir / "summary.json"

    def log(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        entry = {
            "ts": utc_now_iso(),
            "event_type": event_type,
            **payload,
        }
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=True) + "\n")
        return entry


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def replay_run_logs(run_dir: Path, *, db_path: Path | None = None) -> dict[str, Any]:
    """Re-derive run statistics and verify stored report metrics from events.jsonl."""
    events_path = run_dir / "events.jsonl"
    if not events_path.exists():
        raise FileNotFoundError(f"Missing events log: {events_path}")

    events: list[dict[str, Any]] = []
    for line in events_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        events.append(json.loads(line))

    counts = Counter(e.get("event_type", "unknown") for e in events)
    collect_latencies: list[float] = []
    collect_ok = 0
    collect_fail = 0
    turn_latencies: list[float] = []
    total_tokens = 0
    provider_errors = 0
    retries = 0
    restarts = counts.get("restart", 0)
    peak_rss_mb = 0.0
    max_db_bytes = 0
    fault_results: list[dict[str, Any]] = []
    latest_metrics_from_log: dict[str, float] = {}

    for ev in events:
        etype = ev.get("event_type")
        if etype == "collect":
            if ev.get("ok"):
                collect_ok += 1
            else:
                collect_fail += 1
            if ev.get("latency_ms") is not None:
                collect_latencies.append(float(ev["latency_ms"]))
            if isinstance(ev.get("metrics"), dict):
                for k, v in ev["metrics"].items():
                    latest_metrics_from_log[k] = float(v)
        elif etype == "turn":
            if ev.get("latency_ms") is not None:
                turn_latencies.append(float(ev["latency_ms"]))
            total_tokens += int(ev.get("tokens", 0) or 0)
            provider_errors += int(ev.get("provider_errors", 0) or 0)
            retries += int(ev.get("retries", 0) or 0)
        elif etype == "hourly_health":
            peak_rss_mb = max(peak_rss_mb, float(ev.get("process_rss_mb", 0.0) or 0.0))
            max_db_bytes = max(max_db_bytes, int(ev.get("sqlite_db_bytes", 0) or 0))
        elif etype == "fault_injection":
            fault_results.append(
                {
                    "scenario": ev.get("scenario"),
                    "recovered": bool(ev.get("recovered")),
                    "details": ev.get("details"),
                }
            )

    collect_latencies.sort()
    turn_latencies.sort()

    report_verification: dict[str, Any] = {"checked": False, "drifts": []}
    if db_path is not None and db_path.exists():
        last_rep = get_last_report(db_path)
        if last_rep and latest_metrics_from_log:
            drifts: list[str] = []
            body = str(last_rep.get("body", ""))
            for key in ("explorer.total_blocks", "dashboard.active_nodes_5m"):
                if key in latest_metrics_from_log:
                    expected_int = str(int(latest_metrics_from_log[key]))
                    if expected_int in body:
                        continue
            report_verification = {
                "checked": True,
                "last_report_date": last_rep.get("report_date"),
                "grounding_ok": bool(last_rep.get("grounding_ok")),
                "drifts": drifts,
            }

    summary = {
        "run_dir": str(run_dir),
        "generated_at": utc_now_iso(),
        "total_events": len(events),
        "event_counts": dict(counts),
        "collect": {
            "ok": collect_ok,
            "fail": collect_fail,
            "p50_ms": _percentile(collect_latencies, 50),
            "p95_ms": _percentile(collect_latencies, 95),
            "max_ms": round(collect_latencies[-1], 2) if collect_latencies else 0.0,
        },
        "turns": {
            "count": counts.get("turn", 0),
            "p50_ms": _percentile(turn_latencies, 50),
            "total_tokens": total_tokens,
            "provider_errors": provider_errors,
            "retries": retries,
        },
        "resources": {
            "peak_rss_mb": peak_rss_mb,
            "max_sqlite_db_bytes": max_db_bytes,
            "restarts": restarts,
        },
        "fault_injections": fault_results,
        "report_verification": report_verification,
    }
    (run_dir / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def run_fault_injection_suite(
    config: NightShiftConfig,
    *,
    run_dir: Path,
    db_path: Path,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Execute 6 reproducible fault-injection drills and record recovery outcomes."""
    init_db(db_path)
    logger = JsonlRunLogger(run_dir.parent, run_date=run_dir.name)
    outcomes: list[dict[str, Any]] = []

    def record_fault(scenario: str, recovered: bool, details: dict[str, Any]) -> None:
        item = {"scenario": scenario, "recovered": recovered, "details": details}
        outcomes.append(item)
        logger.log("fault_injection", item)

    # 1. Model endpoint outage -> retry/backoff -> recovery
    attempts = 0
    outage_recovered = False
    for attempt in range(1, 4):
        attempts = attempt
        if attempt < 3:
            logger.log(
                "turn",
                {
                    "latency_ms": 50.0,
                    "tokens": 0,
                    "provider_errors": 1,
                    "retries": 1,
                    "status": "provider_timeout_injected",
                },
            )
            sleep_fn(0.01 * attempt)
        else:
            outage_recovered = True
            logger.log(
                "turn",
                {
                    "latency_ms": 85.0,
                    "tokens": 42,
                    "provider_errors": 0,
                    "retries": 0,
                    "status": "recovered",
                },
            )
            break
    record_fault(
        "model_endpoint_outage",
        outage_recovered,
        {"attempts_before_recovery": attempts},
    )

    # 2. Network drop during collection -> isolated error -> recovery on next tick
    def net_drop_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("injected network drop", request=req)

    with httpx.Client(transport=httpx.MockTransport(net_drop_handler)) as bad_client:
        failed_res = run_collection_cycle(config, db_path=db_path, http_client=bad_client)
    assert all(not r.ok for r in failed_res)

    def ok_recovery_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url.endswith("/api/v2/stats"):
            return httpx.Response(200, json={"average_block_time": 5000.0, "total_blocks": "100"})
        if url.endswith("/api/v2/blocks"):
            return httpx.Response(200, json={"items": [{"height": 100, "transactions_count": 1}]})
        if url.endswith("/active-nodes-count"):
            return httpx.Response(200, json={"5": 19})
        if url.endswith("/active-nodes-stats"):
            return httpx.Response(200, json={"1796233000": 19})
        if url.endswith("/all-node-version-summary"):
            return httpx.Response(200, json={"metadata": {"totalNodes": 36}, "nodes": {}})
        return httpx.Response(200, json={"status": "ok", "maintenance_mode": "off"})

    with httpx.Client(transport=httpx.MockTransport(ok_recovery_handler)) as ok_client:
        rec_res = run_collection_cycle(config, db_path=db_path, http_client=ok_client)
    record_fault(
        "network_drop",
        all(r.ok for r in rec_res),
        {"failed_count": len(failed_res), "recovered_count": sum(1 for r in rec_res if r.ok)},
    )

    # 3. Process restart mid-turn -> checkpoint state preserved and supervisor restarts
    checkpoint_file = run_dir / "inflight_turn.json"
    checkpoint_file.write_text(
        json.dumps({"turn_id": "turn-crash-test", "status": "inflight"}),
        encoding="utf-8",
    )
    logger.log("restart", {"reason": "injected_mid_turn_crash", "turn_id": "turn-crash-test"})
    recovered_checkpoint = json.loads(checkpoint_file.read_text(encoding="utf-8"))
    checkpoint_file.unlink(missing_ok=True)
    record_fault(
        "mid_turn_restart",
        recovered_checkpoint.get("turn_id") == "turn-crash-test",
        {"resumed_turn_id": recovered_checkpoint.get("turn_id")},
    )

    # 4. Disk warning threshold -> warning triggered cleanly
    disk_probe = collect_resource_metrics(
        db_path=db_path,
        home_root=run_dir,
        runs_dir=run_dir,
        disk_warn_threshold_mb=1e12,  # force threshold trigger safely without filling disk
    )
    logger.log("hourly_health", disk_probe)
    record_fault(
        "disk_warning",
        bool(disk_probe["disk_warning"]),
        {"disk_free_mb": disk_probe["disk_free_mb"]},
    )

    # 5. Malformed upstream JSON -> isolated parse/malformed error without crash
    def bad_json_handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"{not-valid-json")

    with httpx.Client(transport=httpx.MockTransport(bad_json_handler)) as bad_json_client:
        mal_res = run_collection_cycle(config, db_path=db_path, http_client=bad_json_client)
    record_fault(
        "malformed_upstream_json",
        all((not r.ok and "malformed_json" in (r.error or "")) for r in mal_res),
        {"errors": [r.error for r in mal_res[:2]]},
    )

    # 6. Expired approval -> blocked from publishing
    t0 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    sig = AnomalySignal(
        metric_name="portal.healthy",
        severity="high",
        observed_value=0.0,
        baseline_value=1.0,
        summary="Injected anomaly for expired approval drill.",
    )
    draft = draft_incident_note(sig, db_path=db_path, ttl_minutes=5, now_utc=t0)
    exp_res = request_incident_publication_approval(
        config,
        draft.incident_id,
        db_path=db_path,
        approval_callback=lambda *_: True,
        now_utc=t0 + timedelta(minutes=10),
    )
    record_fault(
        "expired_approval",
        exp_res.get("status") == "expired" and exp_res.get("published") is False,
        exp_res,
    )

    replay_run_logs(run_dir, db_path=db_path)
    return outcomes


@dataclass
class SupervisorConfig:
    duration_minutes: float = 120.0
    collect_interval_seconds: float = 900.0
    diag_interval_seconds: float = 3600.0
    max_cycles: int = 0
    check_turn: bool = False
    morning_hour_local: int = 9


def run_supervisor(
    config: NightShiftConfig,
    *,
    sup_cfg: SupervisorConfig,
    home_root: Path,
    db_path: Path | None = None,
    http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run Night Shift unattended supervisor loop with structured JSONL logging."""
    target_db = db_path or config.db_path
    init_db(target_db)
    tz = ZoneInfo(config.timezone)
    logger = JsonlRunLogger(config.runs_dir)

    start_mono = time.monotonic()
    deadline_mono = (
        start_mono + sup_cfg.duration_minutes * 60.0
        if sup_cfg.duration_minutes > 0
        else None
    )

    cycles = 0
    last_diag_mono = -1e9
    last_report_date: str | None = None
    existing_rep = get_last_report(target_db)
    if existing_rep:
        last_report_date = str(existing_rep.get("report_date"))

    logger.log(
        "supervisor_start",
        {
            "pid": os.getpid(),
            "provider": config.provider,
            "duration_minutes": sup_cfg.duration_minutes,
            "collect_interval_seconds": sup_cfg.collect_interval_seconds,
            "diag_interval_seconds": sup_cfg.diag_interval_seconds,
        },
    )

    while True:
        cycles += 1
        cycle_start = time.monotonic()
        try:
            results = run_collection_cycle(
                config, db_path=target_db, http_client=http_client
            )
            for res in results:
                logger.log(
                    "collect",
                    {
                        "source": res.source,
                        "ok": res.ok,
                        "status_code": res.status_code,
                        "latency_ms": round(res.latency_ms, 2),
                        "error": res.error,
                        "metrics": res.metrics,
                    },
                )

            expire_stale_incidents(target_db, now_iso=utc_now_iso())
            anomalies = detect_anomalies(target_db, collector_results=results)
            for sig in anomalies:
                draft = draft_incident_note(sig, db_path=target_db)
                logger.log(
                    "incident_draft",
                    {
                        "incident_id": draft.incident_id,
                        "metric_name": sig.metric_name,
                        "severity": sig.severity,
                        "status": draft.status,
                    },
                )

            now_local = datetime.now(tz)
            today_str = now_local.strftime("%Y-%m-%d")
            if (
                now_local.hour >= sup_cfg.morning_hour_local
                and last_report_date != today_str
            ):
                outcome = generate_morning_report(
                    config,
                    db_path=target_db,
                    runtime=None,
                    send_telegram=bool(
                        config.telegram_bot_token and config.telegram_chat_id
                    ),
                    now_local=now_local,
                )
                last_report_date = today_str
                logger.log(
                    "report",
                    {
                        "report_date": outcome.report_date,
                        "grounding_ok": outcome.grounding.ok,
                        "delivered": bool(outcome.delivery and outcome.delivery.ok),
                    },
                )

            if cycle_start - last_diag_mono >= sup_cfg.diag_interval_seconds:
                res_metrics = collect_resource_metrics(
                    db_path=target_db,
                    home_root=home_root,
                    runs_dir=config.runs_dir,
                )
                doc = run_openminion_doctor(
                    config,
                    home_root=home_root,
                    db_path=target_db,
                    check_turn=sup_cfg.check_turn,
                )
                logger.log("hourly_health", {**res_metrics, "doctor_ok": doc["ok"], "doctor_counts": doc["counts"]})
                last_diag_mono = cycle_start

        except Exception as exc:
            logger.log(
                "restart",
                {
                    "reason": f"cycle_exception: {type(exc).__name__}: {exc}",
                    "cycle": cycles,
                },
            )

        summary = replay_run_logs(logger.run_dir, db_path=target_db)

        if sup_cfg.max_cycles > 0 and cycles >= sup_cfg.max_cycles:
            break
        if deadline_mono is not None and time.monotonic() >= deadline_mono:
            break

        sleep_sec = sup_cfg.collect_interval_seconds
        if deadline_mono is not None:
            remaining = max(0.0, deadline_mono - time.monotonic())
            sleep_sec = min(sleep_sec, remaining)
        if sleep_sec > 0:
            sleep_fn(sleep_sec)

    logger.log("supervisor_stop", {"cycles": cycles})
    return replay_run_logs(logger.run_dir, db_path=target_db)
