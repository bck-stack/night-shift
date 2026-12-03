"""Sentry reporting: which run-log entries are sent, and that nothing is sent without a DSN."""

from __future__ import annotations

import sentry_sdk

from night_shift import observability as obs


def test_classify_event_flags_everything_that_is_not_a_plain_success() -> None:
    assert obs.classify_event("collect", {"ok": True, "error": None}) is None
    assert obs.classify_event("collect", {"ok": False, "error": "http_502"}) == "error"
    assert obs.classify_event("restart", {"reason": "cycle_exception: RuntimeError: boom"}) == "error"
    assert obs.classify_event("report", {"grounding_ok": False}) == "error"
    assert obs.classify_event("hourly_health", {"doctor_ok": False}) == "error"
    assert obs.classify_event("hourly_health", {"doctor_ok": True, "disk_warning": True}) == "warning"
    assert obs.classify_event("incident_draft", {"incident_id": "inc-1"}) == "warning"
    assert obs.classify_event("verifier", {"verdict": "blocked"}) == "warning"
    assert obs.classify_event("verifier", {"verdict": "approved"}) is None
    assert obs.classify_event("memory_consolidate", {"ok": True}) == "info"
    assert obs.classify_event("hourly_health", {"doctor_ok": True, "disk_warning": False}) is None


def test_report_event_is_silent_without_dsn(monkeypatch) -> None:
    monkeypatch.setattr(obs, "_ENABLED", False)
    sent: list[str] = []
    monkeypatch.setattr(sentry_sdk, "capture_message", lambda msg, level=None: sent.append(msg))
    assert obs.report_event("collect", {"ok": False, "error": "http_502", "source": "explorer"}) is False
    assert sent == []


def test_report_event_sends_failures_with_tags(monkeypatch) -> None:
    monkeypatch.setattr(obs, "_ENABLED", True)
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(sentry_sdk, "capture_message", lambda msg, level=None: sent.append((msg, level)))
    assert obs.report_event("collect", {"ok": False, "error": "http_502", "source": "explorer"}) is True
    assert obs.report_event("collect", {"ok": True, "source": "explorer"}) is False
    assert sent == [("collect [explorer]: http_502", "error")]


def test_init_sentry_never_starts_inside_tests() -> None:
    assert obs.init_sentry(dsn="https://public@example.invalid/1") is False
