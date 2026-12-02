"""SQLite persistence for Cortensor metrics, reports, incidents, and diagnostics."""

from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at TEXT NOT NULL,
    source TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    status_code INTEGER,
    latency_ms REAL NOT NULL,
    ok INTEGER NOT NULL,
    error TEXT,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collected_at TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    metric_value REAL NOT NULL,
    source TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_metrics_name_time
    ON metrics(metric_name, collected_at);

CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    report_date TEXT NOT NULL,
    body TEXT NOT NULL,
    grounding_ok INTEGER NOT NULL,
    grounding_details TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0,
    delivery_target TEXT
);

CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    severity TEXT NOT NULL,
    observed_value REAL NOT NULL,
    baseline_value REAL,
    summary TEXT NOT NULL,
    draft_note TEXT NOT NULL,
    status TEXT NOT NULL,
    decided_at TEXT,
    decision_reason TEXT
);

CREATE TABLE IF NOT EXISTS diagnostics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_at TEXT NOT NULL,
    command TEXT NOT NULL,
    ok INTEGER NOT NULL,
    counts_json TEXT NOT NULL,
    raw_json TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextlib.contextmanager
def connect_db(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    with connect_db(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


def record_snapshot(
    db_path: Path,
    *,
    collected_at: str,
    source: str,
    endpoint: str,
    status_code: int | None,
    latency_ms: float,
    ok: bool,
    error: str | None = None,
    raw_payload: Any = None,
    metrics: dict[str, float] | None = None,
) -> int:
    raw_json = json.dumps(raw_payload, ensure_ascii=True) if raw_payload is not None else None
    with connect_db(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO snapshots (collected_at, source, endpoint, status_code, latency_ms, ok, error, raw_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                collected_at,
                source,
                endpoint,
                status_code,
                latency_ms,
                1 if ok else 0,
                error,
                raw_json,
            ),
        )
        if metrics:
            conn.executemany(
                """
                INSERT INTO metrics (collected_at, metric_name, metric_value, source)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (collected_at, name, float(value), source)
                    for name, value in metrics.items()
                ],
            )
        conn.commit()
        return int(cur.lastrowid)


def get_latest_metrics(db_path: Path) -> dict[str, dict[str, Any]]:
    with connect_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT m.metric_name, m.metric_value, m.collected_at, m.source
            FROM metrics m
            INNER JOIN (
                SELECT metric_name, MAX(id) AS max_id
                FROM metrics
                GROUP BY metric_name
            ) latest ON latest.max_id = m.id
            ORDER BY m.metric_name
            """
        ).fetchall()
    return {
        row["metric_name"]: {
            "value": row["metric_value"],
            "collected_at": row["collected_at"],
            "source": row["source"],
        }
        for row in rows
    }


def get_metric_history(
    db_path: Path, metric_name: str, *, limit: int = 96
) -> list[dict[str, Any]]:
    with connect_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT collected_at, metric_value, source
            FROM metrics
            WHERE metric_name = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (metric_name, limit),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]


def compute_metric_baseline(
    db_path: Path, metric_name: str, *, limit: int = 96
) -> dict[str, float] | None:
    history = get_metric_history(db_path, metric_name, limit=limit)
    values = [float(item["metric_value"]) for item in history]
    if not values:
        return None
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return {
        "count": float(len(values)),
        "mean": mean,
        "min": min(values),
        "max": max(values),
        "stddev": variance ** 0.5,
    }


def save_report(
    db_path: Path,
    *,
    created_at: str,
    report_date: str,
    body: str,
    grounding_ok: bool,
    grounding_details: dict[str, Any],
    delivered: bool,
    delivery_target: str | None = None,
) -> int:
    with connect_db(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO reports (created_at, report_date, body, grounding_ok, grounding_details, delivered, delivery_target)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                report_date,
                body,
                1 if grounding_ok else 0,
                json.dumps(grounding_details, ensure_ascii=True),
                1 if delivered else 0,
                delivery_target,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def get_last_report(db_path: Path) -> dict[str, Any] | None:
    with connect_db(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM reports ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def save_incident(
    db_path: Path,
    *,
    incident_id: str,
    created_at: str,
    expires_at: str,
    metric_name: str,
    severity: str,
    observed_value: float,
    baseline_value: float | None,
    summary: str,
    draft_note: str,
    status: str = "pending_approval",
) -> None:
    with connect_db(db_path) as conn:
        conn.execute(
            """
            INSERT INTO incidents (
                id, created_at, expires_at, metric_name, severity,
                observed_value, baseline_value, summary, draft_note, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                incident_id,
                created_at,
                expires_at,
                metric_name,
                severity,
                observed_value,
                baseline_value,
                summary,
                draft_note,
                status,
            ),
        )
        conn.commit()


def update_incident_status(
    db_path: Path,
    incident_id: str,
    *,
    status: str,
    decided_at: str,
    decision_reason: str = "",
) -> None:
    with connect_db(db_path) as conn:
        conn.execute(
            """
            UPDATE incidents
            SET status = ?, decided_at = ?, decision_reason = ?
            WHERE id = ?
            """,
            (status, decided_at, decision_reason, incident_id),
        )
        conn.commit()


def expire_stale_incidents(db_path: Path, *, now_iso: str) -> list[str]:
    with connect_db(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id FROM incidents
            WHERE status = 'pending_approval' AND expires_at <= ?
            """,
            (now_iso,),
        ).fetchall()
        expired_ids = [r["id"] for r in rows]
        if expired_ids:
            conn.execute(
                """
                UPDATE incidents
                SET status = 'expired', decided_at = ?, decision_reason = 'approval_window_expired'
                WHERE status = 'pending_approval' AND expires_at <= ?
                """,
                (now_iso, now_iso),
            )
            conn.commit()
    return expired_ids


def list_incidents(db_path: Path, *, status: str | None = None) -> list[dict[str, Any]]:
    with connect_db(db_path) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM incidents WHERE status = ? ORDER BY created_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM incidents ORDER BY created_at DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def save_diagnostic(
    db_path: Path,
    *,
    recorded_at: str,
    command: str,
    ok: bool,
    counts: dict[str, Any],
    raw_payload: dict[str, Any],
) -> int:
    with connect_db(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO diagnostics (recorded_at, command, ok, counts_json, raw_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                recorded_at,
                command,
                1 if ok else 0,
                json.dumps(counts, ensure_ascii=True),
                json.dumps(raw_payload, ensure_ascii=True),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
