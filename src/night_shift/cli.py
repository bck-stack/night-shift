"""CLI entrypoint for Cortensor Night Shift."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from night_shift.agent import generate_morning_report, run_collection_cycle
from night_shift.config import NightShiftConfig
from night_shift.diagnostics import collect_resource_metrics, run_openminion_doctor
from night_shift.endurance import (
    JsonlRunLogger,
    SupervisorConfig,
    replay_run_logs,
    run_fault_injection_suite,
    run_supervisor,
)
from night_shift.storage import init_db


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="night-shift")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("collect", help="Run one network signal collection cycle")

    rep = sub.add_parser("report", help="Generate grounded morning report")
    rep.add_argument("--no-telegram", action="store_true")
    rep.add_argument("--no-model", action="store_true")

    doc = sub.add_parser("doctor", help="Run OpenMinion doctor and host resource probe")
    doc.add_argument("--check-turn", action="store_true")

    fi = sub.add_parser("fault-inject", help="Run reproducible fault-injection drills")
    fi.add_argument("--date", default=None)

    sup = sub.add_parser("supervise", help="Run unattended endurance supervisor loop")
    sup.add_argument("--duration-minutes", type=float, default=120.0)
    sup.add_argument("--collect-interval", type=float, default=900.0)
    sup.add_argument("--diag-interval", type=float, default=3600.0)
    sup.add_argument("--max-cycles", type=int, default=0)
    sup.add_argument("--check-turn", action="store_true")

    rpl = sub.add_parser("replay", help="Re-derive run summary from runs/<date>/events.jsonl")
    rpl.add_argument("run_dir", type=Path)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    cfg = NightShiftConfig.from_env(root=root)
    init_db(cfg.db_path)

    if args.command == "collect":
        res = run_collection_cycle(cfg)
        print(json.dumps([r.__dict__ for r in res], indent=2))
        return 0 if all(r.ok for r in res) else 1

    if args.command == "report":
        outcome = generate_morning_report(
            cfg,
            runtime=None,
            send_telegram=not args.no_telegram,
            allow_fallback_on_provider_error=True,
        )
        print(json.dumps({"report_date": outcome.report_date, "grounding_ok": outcome.grounding.ok, "body": outcome.body}, indent=2))
        return 0 if outcome.grounding.ok else 1

    if args.command == "doctor":
        doc_res = run_openminion_doctor(cfg, home_root=root, check_turn=args.check_turn)
        res_metrics = collect_resource_metrics(db_path=cfg.db_path, home_root=root, runs_dir=cfg.runs_dir)
        print(json.dumps({"doctor": doc_res, "resources": res_metrics}, indent=2))
        return 0

    if args.command == "fault-inject":
        logger = JsonlRunLogger(cfg.runs_dir, run_date=args.date)
        outcomes = run_fault_injection_suite(cfg, run_dir=logger.run_dir, db_path=cfg.db_path)
        print(json.dumps(outcomes, indent=2))
        return 0 if all(o["recovered"] for o in outcomes) else 1

    if args.command == "supervise":
        sup_cfg = SupervisorConfig(
            duration_minutes=args.duration_minutes,
            collect_interval_seconds=args.collect_interval,
            diag_interval_seconds=args.diag_interval,
            max_cycles=args.max_cycles,
            check_turn=args.check_turn,
        )
        summary = run_supervisor(cfg, sup_cfg=sup_cfg, home_root=root)
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "replay":
        summary = replay_run_logs(args.run_dir, db_path=cfg.db_path)
        print(json.dumps(summary, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
