"""Static public status page generator."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from night_shift.storage import (
    connect_db,
    get_metric_history,
    get_recent_reports,
    init_db,
    list_incidents,
)

TRACKED_SIGNAL_KEYS = (
    "portal.healthy",
    "portal.tracked_sessions",
    "dashboard.active_nodes_5m",
    "dashboard.total_nodes_registered",
    "explorer.average_block_time_ms",
    "explorer.transactions_today",
    "explorer.total_blocks",
)


def _read_json_if_exists(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def collect_status_data(
    *,
    db_path: Path,
    runs_dir: Path,
) -> dict[str, Any]:
    """Assemble status metrics, 7-day timeline, provider latency, and Portal workload count."""
    init_db(db_path)

    with connect_db(db_path) as conn:
        snap_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END) AS ok_count,
                SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS fail_count,
                AVG(CASE WHEN ok = 1 THEN latency_ms END) AS avg_latency_ms
            FROM snapshots
            """
        ).fetchone()

    total_collects = int(snap_row["total"] or 0) if snap_row else 0
    ok_collects = int(snap_row["ok_count"] or 0) if snap_row else 0
    fail_collects = int(snap_row["fail_count"] or 0) if snap_row else 0
    uptime_pct = round((ok_collects / total_collects) * 100.0, 2) if total_collects else 100.0
    avg_collect_latency_ms = round(float(snap_row["avg_latency_ms"] or 0.0), 2) if snap_row else 0.0

    heartbeat = _read_json_if_exists(runs_dir / "heartbeat.json")
    sup_state = _read_json_if_exists(runs_dir / "supervisor_state.json")

    daily_timeline: list[dict[str, Any]] = []
    portal_requests_served = int(sup_state.get("portal_requests_served", 0) or 0)
    provider_latencies: list[float] = []
    restarts_total = 0

    if runs_dir.is_dir():
        for day_dir in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
            events_file = day_dir / "events.jsonl"
            if not events_file.is_file():
                continue
            d_ok = 0
            d_fail = 0
            d_restarts = 0
            d_portal = 0
            for raw_line in events_file.read_text(encoding="utf-8").splitlines():
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    ev = json.loads(raw_line)
                except ValueError:
                    continue
                et = ev.get("event_type")
                if et == "collect":
                    if ev.get("ok"):
                        d_ok += 1
                    else:
                        d_fail += 1
                elif et == "restart":
                    d_restarts += 1
                elif et == "turn" and ev.get("latency_ms") is not None:
                    provider_latencies.append(float(ev["latency_ms"]))
                    if str(ev.get("provider") or "").startswith("cortensor"):
                        d_portal += 1
                elif et == "portal_compare" and ev.get("portal_ok") is not None:
                    d_portal += 1
            restarts_total += d_restarts
            portal_requests_served = max(portal_requests_served, d_portal) if not sup_state else portal_requests_served
            daily_timeline.append(
                {
                    "date": day_dir.name,
                    "collections_ok": d_ok,
                    "collections_failed": d_fail,
                    "restarts": d_restarts,
                }
            )

    signal_history: dict[str, list[dict[str, Any]]] = {}
    for key in TRACKED_SIGNAL_KEYS:
        hist = get_metric_history(db_path, key, limit=96)
        if hist:
            signal_history[key] = hist

    reports = get_recent_reports(db_path, limit=3)
    incidents = list_incidents(db_path)[:10]

    avg_turn_ms = (
        round(sum(provider_latencies) / len(provider_latencies), 2)
        if provider_latencies
        else 0.0
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "uptime_pct": uptime_pct,
        "collections_ok": ok_collects,
        "collections_failed": fail_collects,
        "avg_collector_latency_ms": avg_collect_latency_ms,
        "avg_provider_turn_ms": avg_turn_ms,
        "provider_fallback_switches": int(sup_state.get("provider_switches", 0) or 0),
        "portal_requests_served_this_week": portal_requests_served,
        "restarts": restarts_total,
        "heartbeat": heartbeat,
        "daily_timeline": daily_timeline[-7:],
        "last_report": reports[0] if reports else None,
        "incidents": incidents,
        "signal_history": signal_history,
    }


def render_status_html(data: dict[str, Any]) -> str:
    last_rep = data.get("last_report") or {}
    rep_body = html.escape(str(last_rep.get("body") or "No report generated yet."))
    rep_date = html.escape(str(last_rep.get("report_date") or "pending"))

    timeline_rows = "".join(
        f"<tr><td>{html.escape(str(row['date']))}</td><td>{row['collections_ok']}</td><td>{row['collections_failed']}</td><td>{row['restarts']}</td></tr>"
        for row in (data.get("daily_timeline") or [])
    ) or "<tr><td colspan='4'>No run directories recorded yet.</td></tr>"

    signal_rows = ""
    for sig, hist in (data.get("signal_history") or {}).items():
        latest = hist[-1]
        vals = [float(item["metric_value"]) for item in hist]
        signal_rows += (
            f"<tr><td class='mono'>{html.escape(sig)}</td>"
            f"<td class='mono'>{latest['metric_value']}</td>"
            f"<td class='mono'>{min(vals):.2f} .. {max(vals):.2f}</td>"
            f"<td>{len(hist)}</td></tr>"
        )
    if not signal_rows:
        signal_rows = "<tr><td colspan='4'>No metric history stored yet.</td></tr>"

    inc_rows = "".join(
        f"<tr><td class='mono'>{html.escape(str(i['id']))}</td><td>{html.escape(str(i['metric_name']))}</td>"
        f"<td>{html.escape(str(i['status']))}</td><td>{html.escape(str(i['summary']))}</td></tr>"
        for i in (data.get("incidents") or [])
    ) or "<tr><td colspan='4'>No incidents recorded.</td></tr>"

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Cortensor Night Shift — Public Status</title>
  <style>
    :root {{ --bg:#f7f6f2; --surface:#fff; --ink:#161a1d; --muted:#56606a; --border:#d7d3c8; --accent:#114b3c; }}
    * {{ box-sizing: border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; line-height:1.5; }}
    .wrap {{ max-width:960px; margin:0 auto; padding:24px 16px 48px; }}
    header {{ border-bottom:2px solid var(--ink); padding-bottom:12px; margin-bottom:20px; }}
    h1 {{ margin:0; font-size:1.55rem; }}
    .sub {{ margin:4px 0 0; color:var(--muted); font-size:0.9rem; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:18px; }}
    .kpi {{ background:var(--surface); border:1px solid var(--border); padding:14px; }}
    .kpi .label {{ font-size:0.78rem; color:var(--muted); text-transform:uppercase; }}
    .kpi .val {{ font-size:1.35rem; font-weight:700; margin-top:4px; }}
    .card {{ background:var(--surface); border:1px solid var(--border); padding:16px; margin-bottom:16px; overflow-x:auto; }}
    h2 {{ margin:0 0 10px; font-size:1.05rem; }}
    pre {{ white-space:pre-wrap; word-break:break-word; margin:0; font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:0.88rem; background:#faf9f5; padding:12px; border:1px solid var(--border); }}
    table {{ width:100%; border-collapse:collapse; font-size:0.88rem; }}
    th, td {{ text-align:left; padding:8px; border-bottom:1px solid var(--border); }}
    th {{ color:var(--muted); font-size:0.78rem; text-transform:uppercase; }}
    .mono {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-variant-numeric:tabular-nums; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Cortensor Night Shift — Network Status</h1>
      <p class="sub">Generated {html.escape(str(data['generated_at']))} UTC · PyClaw (OpenMinion) unattended monitor</p>
    </header>

    <div class="grid">
      <div class="kpi"><div class="label">Collection uptime</div><div class="val">{data['uptime_pct']}%</div></div>
      <div class="kpi"><div class="label">Collections OK / Failed</div><div class="val">{data['collections_ok']} / {data['collections_failed']}</div></div>
      <div class="kpi"><div class="label">Avg collector latency</div><div class="val">{data['avg_collector_latency_ms']} ms</div></div>
      <div class="kpi"><div class="label">Portal requests this week</div><div class="val">{data['portal_requests_served_this_week']}</div></div>
      <div class="kpi"><div class="label">Recoveries / Restarts</div><div class="val">{data['restarts']}</div></div>
      <div class="kpi"><div class="label">Provider fallback switches</div><div class="val">{data['provider_fallback_switches']}</div></div>
    </div>

    <section class="card">
      <h2>Latest Grounded Morning Report ({rep_date})</h2>
      <pre>{rep_body}</pre>
    </section>

    <section class="card">
      <h2>7-Day Run Timeline</h2>
      <table>
        <thead><tr><th>Date</th><th>Collections OK</th><th>Failed</th><th>Recoveries</th></tr></thead>
        <tbody>{timeline_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Tracked Cortensor Signals</h2>
      <table>
        <thead><tr><th>Metric</th><th>Latest</th><th>Window Min .. Max</th><th>Samples</th></tr></thead>
        <tbody>{signal_rows}</tbody>
      </table>
    </section>

    <section class="card">
      <h2>Recent Incidents &amp; Approval Gate</h2>
      <table>
        <thead><tr><th>ID</th><th>Metric</th><th>Status</th><th>Summary</th></tr></thead>
        <tbody>{inc_rows}</tbody>
      </table>
    </section>
  </div>
</body>
</html>"""


def write_status_page(
    *,
    db_path: Path,
    runs_dir: Path,
    out_dir: Path,
) -> dict[str, Any]:
    """Generate docs/status/index.html and docs/status/status.json."""
    data = collect_status_data(db_path=db_path, runs_dir=runs_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.html").write_text(render_status_html(data), encoding="utf-8")
    (out_dir / "status.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=True), encoding="utf-8"
    )
    return data
