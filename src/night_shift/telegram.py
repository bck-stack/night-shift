"""Telegram Bot API sender for Night Shift reports and approved incident alerts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx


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
        resp = active_client.post(url, json=payload)
        if resp.status_code >= 400:
            return TelegramDeliveryResult(
                ok=False,
                status="http_error",
                status_code=resp.status_code,
                message_id=None,
                error=f"telegram_http_{resp.status_code}",
            )
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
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
