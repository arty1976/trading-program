"""Telegram delivery boundary with explicit real-network confirmation."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.alerts.alert_models import (
    AlertDeliveryResult,
    AlertPayload,
    AlertStatus,
)


def format_telegram_message(payload: AlertPayload) -> str:
    lines = [
        f"[{payload.severity.value}] {payload.title}",
        payload.message,
        f"event={payload.event_type}",
    ]
    if payload.symbol:
        lines.append(f"symbol={payload.symbol}")
    if payload.trading_mode:
        lines.append(f"mode={payload.trading_mode}")
    if payload.entity_type and payload.entity_id:
        lines.append(f"entity={payload.entity_type}:{payload.entity_id}")
    return "\n".join(lines)[:4000]


class FakeTelegramTransport:
    """In-memory transport used by tests and unconfirmed smoke commands."""

    def __init__(self, *, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.sent_payloads: list[AlertPayload] = []

    async def send_alert(self, payload: AlertPayload) -> AlertDeliveryResult:
        if self.should_fail:
            return AlertDeliveryResult(
                success=False,
                status=AlertStatus.FAILED,
                error="Fake Telegram transport failure",
            )
        self.sent_payloads.append(payload)
        return AlertDeliveryResult(success=True, status=AlertStatus.SENT)


class TelegramTransport:
    """Real Telegram Bot API transport, disabled unless explicitly confirmed."""

    def __init__(
        self,
        *,
        settings: Any | None = None,
        confirmed: bool = False,
        client: Any | None = None,
    ) -> None:
        if settings is None:
            from backend.config import get_settings

            settings = get_settings()
        self.settings = settings
        self.confirmed = confirmed
        self.client = client

    async def send_alert(self, payload: AlertPayload) -> AlertDeliveryResult:
        if not self.confirmed:
            return self._failed("Real Telegram delivery requires explicit confirmation")
        if not bool(getattr(self.settings, "TELEGRAM_ALERTS_ENABLED", False)):
            return self._failed("Telegram alerts are disabled")

        token = getattr(self.settings, "TELEGRAM_BOT_TOKEN", None)
        chat_id = getattr(self.settings, "TELEGRAM_CHAT_ID", None)
        if not token or not chat_id:
            return self._failed("Telegram credentials are not configured")

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        request_body = {
            "chat_id": chat_id,
            "text": format_telegram_message(payload),
            "disable_web_page_preview": True,
        }
        try:
            network_loggers = [logging.getLogger("httpx"), logging.getLogger("httpcore")]
            previous_disabled = [item.disabled for item in network_loggers]
            for item in network_loggers:
                item.disabled = True
            try:
                if self.client is not None:
                    response = await self.client.post(url, json=request_body)
                else:
                    timeout = float(
                        getattr(self.settings, "TELEGRAM_ALERT_TIMEOUT_SECONDS", 10.0)
                    )
                    async with httpx.AsyncClient(timeout=timeout) as client:
                        response = await client.post(url, json=request_body)
            finally:
                for item, disabled in zip(network_loggers, previous_disabled):
                    item.disabled = disabled
            if not 200 <= int(response.status_code) < 300:
                return self._failed(
                    f"Telegram API returned HTTP {int(response.status_code)}"
                )
            return AlertDeliveryResult(success=True, status=AlertStatus.SENT)
        except Exception:
            return self._failed("Telegram transport request failed")

    @staticmethod
    def _failed(error: str) -> AlertDeliveryResult:
        return AlertDeliveryResult(
            success=False,
            status=AlertStatus.FAILED,
            error=error,
        )
