"""Report layout check, verifier verdict parsing, and console-script lookup inside a venv."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import night_shift.agent as agent_mod
from night_shift.agent import (
    format_grounded_fallback_report,
    is_phone_report_format,
    verify_morning_report_with_subagent,
)
from night_shift.grounding import GroundingResult
from night_shift.observability import classify_event
from night_shift.openminion_ops import resolve_openminion_tool_executable

METRICS = {
    "explorer.total_blocks": 3121054.0,
    "explorer.transactions_today": 37566.0,
    "explorer.average_block_time_ms": 5600.0,
    "dashboard.active_nodes_5m": 19.0,
    "dashboard.total_nodes_registered": 36.0,
    "portal.healthy": 1.0,
    "portal.tracked_sessions": 11.0,
}


def test_template_report_passes_layout_check() -> None:
    body = format_grounded_fallback_report("2026-12-03", METRICS, status_url="https://example.test/status/")
    assert is_phone_report_format(body, "2026-12-03")


def test_raw_label_dump_fails_layout_check() -> None:
    # What the model sent on 2026-12-03: no title, no bullets, raw metric labels.
    body = "\n".join(
        [
            "2026-12-03",
            "Active Nodes (10m): 19",
            "Total Registered Nodes: 36",
            "Average Block Time: 6784ms",
            "Transactions Today: 37380",
            "What changed since yesterday: Baseline day (first recorded run).",
            "Incidents: No incidents.",
        ]
    )
    assert not is_phone_report_format(body, "2026-12-03")
    # wrong date in title also fails
    good = format_grounded_fallback_report("2026-12-03", METRICS)
    assert not is_phone_report_format(good, "2026-12-04")


def _fake_verifier(reply: str):
    def build(**_kw):
        return SimpleNamespace(run=lambda *a, **k: SimpleNamespace(text=reply, stats={"total_tokens": 5}, run_id="r1"))

    return build


def _verify(monkeypatch, reply: str):
    monkeypatch.setattr(agent_mod, "build_verifier_agent", _fake_verifier(reply))
    return verify_morning_report_with_subagent(
        "draft",
        flat_metrics=METRICS,
        baselines_summary={},
        extra_values=[],
        runtime=object(),  # only needs to be non-None
        session_id="morning-2026-12-03",
        grounding=GroundingResult(ok=True, checked_numbers=[], ungrounded_numbers=[], allowed_count=0),
    )


def test_reply_without_verdict_is_unparsed_not_approved(monkeypatch) -> None:
    out = _verify(monkeypatch, "I could not safely update the task conditions. Please restate the current task.")
    assert out.verdict == "unparsed"
    assert out.corrected is False
    assert classify_event("verifier", {"verdict": out.verdict}) == "warning"


def test_explicit_verdicts_still_parse(monkeypatch) -> None:
    assert _verify(monkeypatch, "APPROVED: all numbers match").verdict == "approved"
    assert _verify(monkeypatch, "BLOCKED: 888% is not in metrics").verdict == "blocked"


def test_console_script_found_next_to_venv_python_even_if_python_is_a_symlink(tmp_path: Path, monkeypatch) -> None:
    venv_bin = tmp_path / "venv" / ("Scripts" if sys.platform == "win32" else "bin")
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").write_text("", encoding="utf-8")
    script = venv_bin / ("memctl.exe" if sys.platform == "win32" else "memctl")
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "executable", str(venv_bin / "python"))
    monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
    # A venv python on Linux resolves to the system interpreter outside the venv.
    real_resolve = Path.resolve
    monkeypatch.setattr(
        Path,
        "resolve",
        lambda self, strict=False: Path("/usr/bin/python3") if self.name == "python" else real_resolve(self, strict),
    )
    monkeypatch.setenv("PATH", "")
    assert resolve_openminion_tool_executable("memctl") == str(script)


def test_verifier_prompt_masks_any_report_date(monkeypatch) -> None:
    prompts: list[str] = []

    def build(**_kw):
        def run(prompt, **_k):
            prompts.append(prompt)
            return SimpleNamespace(text="APPROVED: ok", stats={}, run_id="r1")

        return SimpleNamespace(run=run)

    monkeypatch.setattr(agent_mod, "build_verifier_agent", build)
    draft = format_grounded_fallback_report("2027-01-15", METRICS)
    verify_morning_report_with_subagent(
        draft,
        flat_metrics=METRICS,
        baselines_summary={},
        extra_values=[],
        runtime=object(),
        session_id="morning-2027-01-15",
        grounding=GroundingResult(ok=True, checked_numbers=[], ungrounded_numbers=[], allowed_count=0),
    )
    assert "2027-01-15" not in prompts[0]
    assert "Cortensor Night Shift — <REPORT_DATE>" in prompts[0]
