"""Tests for endurance supervisor, diagnostics, fault-injection drills, and replay."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from night_shift.config import NightShiftConfig
from night_shift.diagnostics import collect_resource_metrics
from night_shift.endurance import (
    JsonlRunLogger,
    SupervisorConfig,
    replay_run_logs,
    run_fault_injection_suite,
    run_supervisor,
)
from night_shift.storage import init_db


FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
URL_TO_FIXTURE = {
    "https://explorer.cortensor.network/api/v2/stats": "explorer_stats.json",
    "https://explorer.cortensor.network/api/v2/blocks": "explorer_blocks.json",
    "https://db-be-mainnet1.cortensor.network/active-nodes-count": "dashboard_active_nodes_count.json",
    "https://db-be-mainnet1.cortensor.network/active-nodes-stats": "dashboard_active_nodes_stats.json",
    "https://db-be-mainnet1.cortensor.network/all-node-version-summary": "dashboard_node_versions.json",
    "https://api.cortensor.app/health": "portal_health.json",
}


def _fixture_client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        fname = URL_TO_FIXTURE.get(str(request.url))
        if not fname:
            return httpx.Response(404, json={"error": "not found"})
        env = json.loads((FIXTURES_DIR / fname).read_text(encoding="utf-8"))
        return httpx.Response(env["status_code"], json=env["body"])

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fault_injection_suite_and_replay(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("NIGHT_SHIFT_DB_PATH", str(tmp_path / "night_shift.db"))
    monkeypatch.setenv("NIGHT_SHIFT_RUNS_DIR", str(tmp_path / "runs"))
    cfg = NightShiftConfig.from_env(root=tmp_path)
    init_db(cfg.db_path)

    logger = JsonlRunLogger(cfg.runs_dir, run_date="2026-12-02")
    outcomes = run_fault_injection_suite(
        cfg,
        run_dir=logger.run_dir,
        db_path=cfg.db_path,
        sleep_fn=lambda _: None,
    )
    assert len(outcomes) == 6
    assert all(o["recovered"] for o in outcomes), outcomes

    replayed = replay_run_logs(logger.run_dir, db_path=cfg.db_path)
    assert replayed["event_counts"]["fault_injection"] == 6
    assert replayed["resources"]["restarts"] == 1
    assert replayed["turns"]["provider_errors"] == 2
    assert replayed["turns"]["retries"] == 2


def test_supervisor_cycles_and_resource_probe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("NIGHT_SHIFT_DB_PATH", str(tmp_path / "night_shift.db"))
    monkeypatch.setenv("NIGHT_SHIFT_RUNS_DIR", str(tmp_path / "runs"))
    cfg = NightShiftConfig.from_env(root=tmp_path)
    init_db(cfg.db_path)

    # Stub doctor call in unit test for speed; real doctor is tested separately
    monkeypatch.setattr(
        "night_shift.endurance.run_openminion_doctor",
        lambda *a, **kw: {"ok": True, "counts": {"ok": 20, "warn": 6, "fail": 0}},
    )

    sup_cfg = SupervisorConfig(
        duration_minutes=0.0,
        collect_interval_seconds=0.0,
        diag_interval_seconds=0.0,
        max_cycles=2,
        check_turn=False,
    )
    with _fixture_client() as client:
        summary = run_supervisor(
            cfg,
            sup_cfg=sup_cfg,
            home_root=tmp_path,
            db_path=cfg.db_path,
            http_client=client,
            sleep_fn=lambda _: None,
        )

    assert summary["collect"]["ok"] == 12
    assert summary["collect"]["fail"] == 0
    assert summary["event_counts"]["hourly_health"] == 2
    assert summary["resources"]["peak_rss_mb"] > 0

    res = collect_resource_metrics(
        db_path=cfg.db_path,
        home_root=tmp_path,
        runs_dir=cfg.runs_dir,
    )
    assert res["sqlite_db_bytes"] > 0
