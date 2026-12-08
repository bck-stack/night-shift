"""Telegram failures are reported, and retried only where a retry cannot post twice."""

from __future__ import annotations

import httpx
import pytest

import night_shift.telegram as tg


@pytest.fixture()
def reported(monkeypatch):
    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(tg, "RETRY_DELAY_SECONDS", 0.0)
    monkeypatch.setattr(tg, "SEND_SECOND_RETRY_DELAY_SECONDS", 0.0)
    monkeypatch.setattr(tg, "capture_problem", lambda msg, where, level="error": seen.append(("problem", where)))
    monkeypatch.setattr(tg, "capture_handled", lambda exc, where, level="warning": seen.append((level, where)))
    return seen


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_get_updates_http_error_is_reported_not_swallowed(reported) -> None:
    with _client(lambda r: httpx.Response(409, json={"ok": False, "description": "Conflict"})) as c:
        assert tg.fetch_telegram_updates(bot_token="t", client=c) == []
    assert reported == [("problem", "telegram.py:getUpdates_http")]


def test_get_updates_api_refusal_is_reported(reported) -> None:
    with _client(lambda r: httpx.Response(200, json={"ok": False, "description": "Unauthorized"})) as c:
        assert tg.fetch_telegram_updates(bot_token="t", client=c) == []
    assert reported == [("problem", "telegram.py:getUpdates_api")]


def test_get_updates_reset_is_retried_once_and_still_reported(reported) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("[Errno 104] Connection reset by peer", request=request)
        return httpx.Response(200, json={"ok": True, "result": [{"update_id": 7}]})

    with _client(handler) as c:
        assert tg.fetch_telegram_updates(bot_token="t", client=c) == [{"update_id": 7}]
    assert calls["n"] == 2
    assert reported == [("warning", "telegram.py:getUpdates_first_try")]


def test_get_updates_failing_twice_is_an_error(reported) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 101] Network is unreachable", request=request)

    with _client(handler) as c:
        assert tg.fetch_telegram_updates(bot_token="t", client=c) == []
    assert reported == [("warning", "telegram.py:getUpdates_first_try"), ("error", "telegram.py:getUpdates")]


def test_send_is_retried_when_no_connection_was_made(reported) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("[Errno 101] Network is unreachable", request=request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 5}})

    with _client(handler) as c:
        res = tg.send_telegram_message("hi", bot_token="t", chat_id="1", client=c)
    assert res.ok and res.message_id == 5 and calls["n"] == 2


def test_send_is_not_retried_after_a_read_timeout(reported) -> None:
    """The message may already be posted; a retry could post it twice."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("timed out", request=request)

    with _client(handler) as c:
        res = tg.send_telegram_message("hi", bot_token="t", chat_id="1", client=c)
    assert not res.ok and calls["n"] == 1
    assert reported == [("error", "telegram.py:sendMessage")]


def test_send_refusal_is_reported(reported) -> None:
    with _client(lambda r: httpx.Response(200, json={"ok": False, "description": "Bad Request: chat not found"})) as c:
        res = tg.send_telegram_message("hi", bot_token="t", chat_id="1", client=c)
    assert res.status == "api_error"
    assert reported == [("problem", "telegram.py:sendMessage_api")]


def test_send_tries_a_third_time_when_two_connects_fail(reported) -> None:
    """7 Dec: Telegram dropped SYNs for about 20 s; a longer blip than one retry must not lose the report."""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            raise httpx.ConnectError("[Errno 104] Connection reset by peer", request=request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 9}})

    with _client(handler) as c:
        res = tg.send_telegram_message("hi", bot_token="t", chat_id="1", client=c)
    assert res.ok and res.message_id == 9 and calls["n"] == 3
    assert reported == [("warning", "telegram.py:sendMessage_first_try")]


def test_send_failing_three_connects_is_an_error(reported) -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ConnectError("[Errno 101] Network is unreachable", request=request)

    with _client(handler) as c:
        res = tg.send_telegram_message("hi", bot_token="t", chat_id="1", client=c)
    assert not res.ok and calls["n"] == 3
    assert reported == [("warning", "telegram.py:sendMessage_first_try"), ("error", "telegram.py:sendMessage")]
