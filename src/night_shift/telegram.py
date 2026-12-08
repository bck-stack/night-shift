"""Telegram Bot API sender for Night Shift reports and approved incident alerts."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx
from night_shift.observability import capture_handled, capture_problem

# getUpdates is safe to repeat (the offset decides what comes back), so any
# transport blip gets one retry. sendMessage is retried only when no connection
# was made at all; after that the message may already have been delivered, and a
# retry could post it twice.
_POLL_RETRY_ERRORS = (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError)
_SEND_RETRY_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)
RETRY_DELAY_SECONDS = 2.0
# A send that never connected can be repeated without posting twice. The packet log on the VM
# showed Telegram's address dropping SYNs for about 20 s (7 Dec 14:09) and resetting a TLS
# handshake (8 Dec 09:04); one retry 2 s later covered both, a longer blip would have lost the
# morning report. Sends now try a third time after this pause.
SEND_SECOND_RETRY_DELAY_SECONDS = 20.0


def _post_until_connected(client: httpx.Client, url: str, where: str, **kwargs):
    """POST, repeating only when no connection was made (so nothing was posted)."""
    try:
        return client.post(url, **kwargs)
    except _SEND_RETRY_ERRORS as first_exc:
        capture_handled(first_exc, f"telegram.py:{where}_first_try")
    for delay in (RETRY_DELAY_SECONDS, SEND_SECOND_RETRY_DELAY_SECONDS):
        time.sleep(delay)
        try:
            return client.post(url, **kwargs)
        except _SEND_RETRY_ERRORS as exc:
            last_exc = exc
    raise last_exc


@dataclass(frozen=True)
class TelegramDeliveryResult:
    ok: bool
    status: str
    status_code: int | None
    message_id: int | None
    error: str | None


def send_telegram_message(
    text: str,
    *,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
) -> TelegramDeliveryResult:
    token = bot_token.strip()
    target = chat_id.strip()
    if not token or not target:
        return TelegramDeliveryResult(
            ok=False,
            status="skipped_unconfigured",
            status_code=None,
            message_id=None,
            error="TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured",
        )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload: dict[str, Any] = {
        "chat_id": target,
        "text": text,
        "disable_web_page_preview": True,
    }
    own_client = client is None
    active_client = client or httpx.Client(timeout=15.0)
    try:
        resp = _post_until_connected(active_client, url, "sendMessage", json=payload)
        if resp.status_code >= 400:
            capture_problem(f"telegram sendMessage failed: http {resp.status_code}", "telegram.py:sendMessage_http")
            return TelegramDeliveryResult(
                ok=False,
                status="http_error",
                status_code=resp.status_code,
                message_id=None,
                error=f"telegram_http_{resp.status_code}",
            )
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
            capture_problem(
                "telegram sendMessage refused: "
                + str(data.get("description") if isinstance(data, dict) else "invalid_response"),
                "telegram.py:sendMessage_api",
            )
            return TelegramDeliveryResult(
                ok=False,
                status="api_error",
                status_code=resp.status_code,
                message_id=None,
                error=str(data.get("description") if isinstance(data, dict) else "invalid_response"),
            )
        result = data.get("result") or {}
        msg_id = result.get("message_id") if isinstance(result, dict) else None
        return TelegramDeliveryResult(
            ok=True,
            status="sent",
            status_code=resp.status_code,
            message_id=int(msg_id) if msg_id is not None else None,
            error=None,
        )
    except (httpx.HTTPError, ValueError) as exc:
        capture_handled(exc, "telegram.py:sendMessage", level="error")
        return TelegramDeliveryResult(
            ok=False,
            status="network_error",
            status_code=None,
            message_id=None,
            error=f"{type(exc).__name__}: {exc}",
        )
    finally:
        if own_client:
            active_client.close()


def send_telegram_photo(
    png: bytes,
    *,
    caption: str,
    bot_token: str,
    chat_id: str,
    client: httpx.Client | None = None,
) -> TelegramDeliveryResult:
    """sendPhoto with the same rules as sendMessage: read Telegram's answer, retry only before connecting."""
    token = bot_token.strip()
    target = chat_id.strip()
    if not token or not target:
        return TelegramDeliveryResult(
            ok=False,
            status="skipped_unconfigured",
            status_code=None,
            message_id=None,
            error="TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is not configured",
        )
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    form = {"chat_id": target, "caption": caption[:1024]}
    files = {"photo": ("night-shift-morning.png", png, "image/png")}
    own_client = client is None
    active_client = client or httpx.Client(timeout=30.0)
    try:
        resp = _post_until_connected(active_client, url, "sendPhoto", data=form, files=files)
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code >= 400 or not isinstance(data, dict) or not data.get("ok"):
            reason = str(data.get("description")) if isinstance(data, dict) else f"http {resp.status_code}"
            capture_problem(f"telegram sendPhoto refused: {reason}", "telegram.py:sendPhoto")
            return TelegramDeliveryResult(
                ok=False,
                status="api_error" if isinstance(data, dict) else "http_error",
                status_code=resp.status_code,
                message_id=None,
                error=reason,
            )
        result = data.get("result") or {}
        msg_id = result.get("message_id") if isinstance(result, dict) else None
        return TelegramDeliveryResult(
            ok=True,
            status="sent",
            status_code=resp.status_code,
            message_id=int(msg_id) if msg_id is not None else None,
            error=None,
        )
    except httpx.HTTPError as exc:
        capture_handled(exc, "telegram.py:sendPhoto", level="error")
        return TelegramDeliveryResult(
            ok=False,
            status="network_error",
            status_code=None,
            message_id=None,
            error=type(exc).__name__,
        )
    finally:
        if own_client:
            active_client.close()


def split_telegram_message(text: str, *, max_len: int = 4000) -> list[str]:
    """Split long Telegram messages along line boundaries below Telegram's 4096-char limit."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    current: list[str] = []
    cur_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current:
                chunks.append("".join(current).rstrip())
                current, cur_len = [], 0
            for idx in range(0, len(line), max_len):
                chunks.append(line[idx : idx + max_len])
            continue
        if cur_len + len(line) > max_len and current:
            chunks.append("".join(current).rstrip())
            current, cur_len = [], 0
        current.append(line)
        cur_len += len(line)
    if current:
        chunks.append("".join(current).rstrip())
    return [c for c in chunks if c]


def fetch_telegram_updates(
    *,
    bot_token: str,
    offset: int = 0,
    limit: int = 20,
    client: httpx.Client | None = None,
) -> list[dict[str, Any]]:
    """Poll Telegram Bot API getUpdates once (non-blocking timeout=0)."""
    token = bot_token.strip()
    if not token:
        return []
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    own_client = client is None
    active_client = client or httpx.Client(timeout=10.0)
    params = {"offset": offset, "limit": limit, "timeout": 0}
    try:
        try:
            resp = active_client.get(url, params=params)
        except _POLL_RETRY_ERRORS as first_exc:
            capture_handled(first_exc, "telegram.py:getUpdates_first_try")
            time.sleep(RETRY_DELAY_SECONDS)
            resp = active_client.get(url, params=params)
        if resp.status_code >= 400:
            capture_problem(f"telegram getUpdates failed: http {resp.status_code}", "telegram.py:getUpdates_http")
            return []
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
            capture_problem(
                "telegram getUpdates refused: "
                + str(data.get("description") if isinstance(data, dict) else "invalid_response"),
                "telegram.py:getUpdates_api",
            )
            return []
        result = data.get("result")
        return result if isinstance(result, list) else []
    except (httpx.HTTPError, ValueError) as exc:
        capture_handled(exc, "telegram.py:getUpdates", level="error")
        return []
    finally:
        if own_client:
            active_client.close()
