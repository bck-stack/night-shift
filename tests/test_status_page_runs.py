"""The public status page counts only dated run folders and shows process starts."""

from __future__ import annotations

import json
from pathlib import Path

from night_shift.status_page import collect_status_data
from night_shift.storage import init_db


def _write(path: Path, events: list[dict]) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")


def test_only_dated_run_folders_are_counted(tmp_path: Path) -> None:
    db = tmp_path / "night_shift.db"
    init_db(db)
    runs = tmp_path / "runs"
    _write(runs / "2026-12-03", [
        {"event_type": "supervisor_start"},
        {"event_type": "collect", "ok": True},
        {"event_type": "collect", "ok": False},
        {"event_type": "restart"},
    ])
    _write(runs / "sample-soak", [{"event_type": "collect", "ok": True}] * 5)
    _write(runs / "2026-12-03-faults", [{"event_type": "restart"}])

    data = collect_status_data(db_path=db, runs_dir=runs)

    assert [row["date"] for row in data["daily_timeline"]] == ["2026-12-03"]
    row = data["daily_timeline"][0]
    assert (row["collections_ok"], row["collections_failed"], row["starts"]) == (1, 1, 1)
    assert data["process_starts"] == 1
    assert data["restarts"] == 1
