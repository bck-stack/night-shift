"""OpenMinion agent core: tools, memory, scheduled collection, and morning reports."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from openminion import APIRuntime, Agent, tool

from night_shift.collectors import CollectorResult, run_all_collectors
from night_shift.config import NightShiftConfig
from night_shift.grounding import GroundingResult, verify_report_grounding
from night_shift.storage import (
    compute_metric_baseline,
    get_last_report,
    get_latest_metrics,
    init_db,
    save_report,
    utc_now_iso,
)
from night_shift.telegram import TelegramDeliveryResult, send_telegram_message


MORNING_INSTRUCTIONS = (
    "You are Night Shift, a concise Cortensor network operations reporter. "
    "Write a 5 to 8 line plain-language morning status note from the stored metrics. "
    "Every number you write must appear verbatim in the metrics or computed baselines provided. "
    "Do not invent figures, forecasts, or percentages. If a metric is missing, state that it is missing."
)


@dataclass(frozen=True)
class MorningReportOutcome:
    report_date: str
    body: str
    grounding: GroundingResult
    delivery: TelegramDeliveryResult | None
    used_model: bool
    session_id: str
    run_id: str | None
    error: str | None = None


def build_night_shift_tools(
    config: NightShiftConfig,
    *,
    db_path: Path | None = None,
    http_client: httpx.Client | None = None,
) -> list[Any]:
    """Create OpenMinion @tool callables bound to the project's SQLite store."""
    target_db = db_path or config.db_path
    init_db(target_db)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def collect_cortensor_signals() -> str:
        """Collect current metrics from Cortensor Explorer, Dashboard backend, and Portal health."""
        results = run_all_collectors(config, db_path=target_db, client=http_client)
        summary = [
            {
                "source": r.source,
                "ok": r.ok,
                "latency_ms": round(r.latency_ms, 2),
                "metric_count": len(r.metrics),
                "error": r.error,
            }
            for r in results
        ]
        return json.dumps(summary, ensure_ascii=True)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def query_latest_metrics() -> str:
        """Return the latest recorded Cortensor network metrics from SQLite."""
        latest = get_latest_metrics(target_db)
        return json.dumps(latest, ensure_ascii=True)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def query_metric_baseline(metric_name: str) -> str:
        """Return rolling mean, min, max, and sample count for one Cortensor metric."""
        baseline = compute_metric_baseline(target_db, metric_name)
        return json.dumps(baseline or {"error": "no_history"}, ensure_ascii=True)

    @tool(min_scope="READ_ONLY", idempotent=True)
    def query_last_morning_report() -> str:
        """Return the most recent morning report stored in SQLite."""
        report = get_last_report(target_db)
        return json.dumps(report or {"status": "none"}, ensure_ascii=True)

    return [
        collect_cortensor_signals,
        query_latest_metrics,
        query_metric_baseline,
        query_last_morning_report,
    ]


def build_night_shift_agent(
    config: NightShiftConfig,
    *,
    runtime: APIRuntime | None = None,
    db_path: Path | None = None,
    http_client: httpx.Client | None = None,
    session_id: str = "night-shift-daily",
    include_builtin_memory_tools: bool = False,
) -> Agent[str, str]:
    """Instantiate the primary OpenMinion monitoring agent."""
    tools = build_night_shift_tools(
        config, db_path=db_path, http_client=http_client
    )
    if include_builtin_memory_tools:
        tools.extend(["memory_search", "memory_write"])
    return Agent(
        name="night-shift",
        agent_id="night-shift",
        session_id=session_id,
        instructions=MORNING_INSTRUCTIONS,
        tools=tools,
        runtime=runtime,
    )


def record_memory_summary(
    runtime: APIRuntime | None,
    *,
    key: str,
    title: str,
    content: dict[str, Any],
) -> bool:
    """Persist qualitative operational state via OpenMinion's memory assembly when available.

    Numeric time-series stay in SQLite because OpenMinion memory_v2 caps facts
    (memory_max_facts=200) and targets semantic recall rather than 15-min rolling series.
    """
    if runtime is None:
        return False
    try:
        assembly = runtime.resolve_memory_assembly()
        service = getattr(assembly, "service", None) or getattr(assembly, "memory_service", None)
        write_fn = getattr(service, "write_record", None) or getattr(service, "upsert", None)
        if callable(write_fn):
            write_fn(
                record_type="fact",
                key=key,
                title=title,
                content=content,
            )
            return True
    except Exception:
        return False
    return False


def format_grounded_fallback_report(
    report_date: str,
    flat_metrics: dict[str, float],
) -> str:
    """Deterministic plain-language 6-line fallback built strictly from stored metrics."""
    blocks = flat_metrics.get("explorer.total_blocks")
    tx_today = flat_metrics.get("explorer.transactions_today")
    block_ms = flat_metrics.get("explorer.average_block_time_ms")
    active_nodes = flat_metrics.get("dashboard.active_nodes_5m")
    total_nodes = flat_metrics.get("dashboard.total_nodes_registered")
    portal_ok = flat_metrics.get("portal.healthy")
    tracked_sess = flat_metrics.get("portal.tracked_sessions")

    lines = [f"Cortensor Night Shift ({report_date}):"]
    if blocks is not None and tx_today is not None:
        lines.append(
            f"- Explorer: {int(blocks)} total blocks, {int(tx_today)} transactions today."
        )
    if block_ms is not None:
        lines.append(f"- Block cadence: {round(block_ms / 1000.0, 2)}s average block time.")
    if active_nodes is not None and total_nodes is not None:
        lines.append(
            f"- Network nodes: {int(active_nodes)} active (5m) out of {int(total_nodes)} registered."
        )
    if portal_ok is not None:
        state = "ok" if portal_ok >= 1.0 else "degraded"
        sess_note = f", {int(tracked_sess)} tracked router sessions" if tracked_sess is not None else ""
        lines.append(f"- Portal gateway: {state}{sess_note}.")
    if len(lines) == 1:
        lines.append("- No stored metrics available yet.")
    return "\n".join(lines[:8])


def generate_morning_report(
    config: NightShiftConfig,
    *,
    db_path: Path | None = None,
    runtime: APIRuntime | None = None,
    telegram_client: httpx.Client | None = None,
    send_telegram: bool = True,
    now_local: datetime | None = None,
    allow_fallback_on_provider_error: bool = False,
) -> MorningReportOutcome:
    """Generate, ground-check, store, and optionally send the 09:00 Turkey morning report."""
    target_db = db_path or config.db_path
    init_db(target_db)
    tz = ZoneInfo(config.timezone)
    local_dt = now_local or datetime.now(tz)
    report_date = local_dt.strftime("%Y-%m-%d")

    latest = get_latest_metrics(target_db)
    flat_metrics = {k: float(v["value"]) for k, v in latest.items()}

    extra_values: list[float] = []
    baselines_summary: dict[str, dict[str, float]] = {}
    for key in (
        "dashboard.active_nodes_5m",
        "explorer.average_block_time_ms",
        "explorer.transactions_today",
        "portal.tracked_sessions",
    ):
        b = compute_metric_baseline(target_db, key)
        if b is not None:
            baselines_summary[key] = b
            extra_values.extend([b["mean"], b["min"], b["max"]])

    last_rep = get_last_report(target_db)
    prompt = (
        f"Morning report date: {report_date} (09:00 {config.timezone}).\n"
        f"Latest stored Cortensor metrics:\n{json.dumps(flat_metrics, indent=2, sort_keys=True)}\n"
        f"Rolling baselines:\n{json.dumps(baselines_summary, indent=2, sort_keys=True)}\n"
        f"Previous report date: {last_rep['report_date'] if last_rep else 'none'}.\n"
        "Write 5 to 8 plain lines summarizing network health. Use ONLY numbers from the metrics or baselines above."
    )

    session_id = f"morning-{report_date}"
    run_id: str | None = None
    used_model = False
    draft_text = ""
    model_error: str | None = None

    if runtime is not None:
        agent = Agent(
            name="night-shift",
            agent_id="night-shift",
            session_id=session_id,
            instructions=MORNING_INSTRUCTIONS,
            tools=[],
            runtime=runtime,
        )
        try:
            res = agent.run(prompt, session_id=session_id, timeout_seconds=120.0)
            draft_text = res.text.strip()
            run_id = res.run_id
            used_model = True
        except Exception as exc:
            model_error = f"{type(exc).__name__}: {exc}"
            if not allow_fallback_on_provider_error:
                raise
            draft_text = format_grounded_fallback_report(report_date, flat_metrics)
    else:
        draft_text = format_grounded_fallback_report(report_date, flat_metrics)

    grounding = verify_report_grounding(
        draft_text, flat_metrics, extra_values=extra_values
    )

    if not grounding.ok and runtime is not None:
        retry_prompt = (
            f"Your draft contained ungrounded numbers {grounding.ungrounded_numbers}. "
            "Rewrite the 5 to 8 line morning report using ONLY numbers present in this JSON:\n"
            f"{json.dumps(flat_metrics, sort_keys=True)}"
        )
        try:
            retry_res = agent.run(
                retry_prompt, session_id=session_id, timeout_seconds=120.0
            )
            draft_text = retry_res.text.strip()
            run_id = retry_res.run_id or run_id
            grounding = verify_report_grounding(
                draft_text, flat_metrics, extra_values=extra_values
            )
        except Exception as exc:
            model_error = f"{type(exc).__name__}: {exc}"

    delivery: TelegramDeliveryResult | None = None
    if grounding.ok and send_telegram:
        delivery = send_telegram_message(
            draft_text,
            bot_token=config.telegram_bot_token,
            chat_id=config.telegram_chat_id,
            client=telegram_client,
        )

    save_report(
        target_db,
        created_at=utc_now_iso(),
        report_date=report_date,
        body=draft_text,
        grounding_ok=grounding.ok,
        grounding_details={
            "checked_numbers": grounding.checked_numbers,
            "ungrounded_numbers": grounding.ungrounded_numbers,
            "used_model": used_model,
            "run_id": run_id,
            "model_error": model_error,
        },
        delivered=bool(delivery and delivery.ok),
        delivery_target=config.telegram_chat_id if (delivery and delivery.ok) else None,
    )

    if grounding.ok:
        record_memory_summary(
            runtime,
            key=f"fact:morning_report_{report_date}",
            title=f"Morning report {report_date}",
            content={"date": report_date, "body": draft_text},
        )

    return MorningReportOutcome(
        report_date=report_date,
        body=draft_text,
        grounding=grounding,
        delivery=delivery,
        used_model=used_model,
        session_id=session_id,
        run_id=run_id,
        error=model_error,
    )


def register_openminion_collection_task(
    runtime: APIRuntime,
    *,
    interval_minutes: int = 15,
) -> dict[str, Any]:
    """Inspect OpenMinion scheduler readiness and return schedule specification."""
    readiness = runtime.scheduler_readiness()
    return {
        "task_id": "night-shift-collect-15m",
        "cadence": f"every {interval_minutes}m",
        "scheduler_readiness": readiness,
    }


def run_collection_cycle(
    config: NightShiftConfig,
    *,
    db_path: Path | None = None,
    http_client: httpx.Client | None = None,
) -> list[CollectorResult]:
    target_db = db_path or config.db_path
    init_db(target_db)
    return run_all_collectors(config, db_path=target_db, client=http_client)
