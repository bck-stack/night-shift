"""Optional Sentry reporting for unattended runs.

Sentry is enabled only when ``SENTRY_DSN`` is set. Every event written to the run log is
checked by :func:`classify_event`; anything that is not a plain success (failed collection,
error field, restart, incident draft, blocked or corrected report, failed health probe,
memory maintenance result) is sent as a Sentry event with the event type and source as tags.
Unhandled exceptions are captured by the SDK itself. No message bodies, chat IDs or keys are
attached; only the run-log fields listed in ``_SAFE_FIELDS``.
"""

from __future__ import annotations

import logging
import os
from importlib import metadata
from typing import Any

try:  # pragma: no cover - import guard
    import sentry_sdk
    from sentry_sdk.integrations.logging import LoggingIntegration
except ImportError:  # pragma: no cover
    sentry_sdk = None  # type: ignore[assignment]
    LoggingIntegration = None  # type: ignore[assignment]

_ENABLED = False

_SAFE_FIELDS = (
    "source",
    "ok",
    "status_code",
    "latency_ms",
    "error",
    "transient_error",
    "reason",
    "cycle",
    "incident_id",
    "metric_name",
    "verdict",
    "corrected",
    "report_date",
    "grounding_ok",
    "doctor_ok",
    "disk_warning",
    "process_rss_mb",
    "provider",
    "model",
    "reason_code",
)


def init_sentry(*, dsn: str | None = None, environment: str | None = None) -> bool:
    """Initialise Sentry once if a DSN is configured. Returns True when reporting is active."""
    global _ENABLED
    if _ENABLED:
        return True
    dsn = (dsn if dsn is not None else os.environ.get("SENTRY_DSN", "")).strip()
    if not dsn or sentry_sdk is None or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        version = metadata.version("cortensor-night-shift")
    except metadata.PackageNotFoundError:  # pragma: no cover
        version = "0.0.0"
    sentry_sdk.init(
        dsn=dsn,
        environment=environment or os.environ.get("SENTRY_ENVIRONMENT", "production"),
        release=f"night-shift@{version}",
        traces_sample_rate=0.0,
        send_default_pii=False,
        server_name=os.environ.get("SENTRY_SERVER_NAME", "night-shift"),
        integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.WARNING)],
    )
    _ENABLED = True
    return True


def classify_event(event_type: str, payload: dict[str, Any]) -> str | None:
    """Return a Sentry level for run-log entries that deserve attention, else None."""
    if event_type == "restart":
        return "error"
    if payload.get("ok") is False or payload.get("error"):
        return "error"
    if payload.get("grounding_ok") is False or payload.get("doctor_ok") is False:
        return "error"
    if payload.get("transient_error"):
        # Recovered on retry: the data was collected, but the upstream blip is a
        # real signal and must stay visible, one level below a failed collection.
        return "warning"
    if payload.get("disk_warning") is True:
        return "warning"
    if event_type == "incident_draft":
        return "warning"
    if event_type == "verifier" and str(payload.get("verdict", "")).lower() in {"blocked", "corrected", "error", "unparsed"}:
        return "warning"
    if event_type in {"memory_consolidate", "kill_switch_audit", "supervisor_start", "supervisor_stop"}:
        return "info"
    return None


def report_event(event_type: str, payload: dict[str, Any]) -> bool:
    """Send a run-log entry to Sentry when it is not a plain success. Returns True if sent."""
    level = classify_event(event_type, payload)
    if level is None or not _ENABLED or sentry_sdk is None:
        return False
    source = str(payload.get("source") or "")
    transient = payload.get("transient_error")
    detail = payload.get("error") or (f"recovered after retry: {transient}" if transient else "") or payload.get("reason") or payload.get("reason_code") or payload.get("verdict") or ""
    message = f"{event_type}{f' [{source}]' if source else ''}{f': {detail}' if detail else ''}"
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("event_type", event_type)
        if source:
            scope.set_tag("source", source)
        scope.set_context("run_log", {k: payload[k] for k in _SAFE_FIELDS if k in payload})
        scope.fingerprint = ["night-shift", event_type, source, str(payload.get("error") or payload.get("reason_code") or ""), "retried" if transient else ""]
        sentry_sdk.capture_message(message[:300], level=level)
    return True


def capture_handled(exc: BaseException, where: str) -> None:
    """Report an exception that the code caught and handled (fallback paths). No-op without a DSN."""
    if not _ENABLED or sentry_sdk is None:
        return
    with sentry_sdk.new_scope() as scope:
        scope.set_tag("caught_at", where)
        scope.set_level("warning")
        sentry_sdk.capture_exception(exc)
