"""Typed, secret-safe operational alert contracts."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator

from backend.security.masking import mask_string


class AlertSeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class AlertStatus(StrEnum):
    PENDING = "PENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    SUPPRESSED = "SUPPRESSED"


class AlertChannel(StrEnum):
    TELEGRAM = "TELEGRAM"


_FORBIDDEN_DETAIL_KEYS = (
    "token",
    "secret",
    "password",
    "account_no",
    "account_number",
    "chat_id",
    "raw_broker",
    "broker_response",
    "raw_qwen",
    "qwen_response",
)


def sanitize_alert_text(value: Any) -> str:
    text = mask_string(value)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "********", text, flags=re.IGNORECASE)
    text = re.sub(r"\b\d{6,}:[A-Za-z0-9_-]{10,}\b", "********", text)
    text = re.sub(r"(?<!\d)-?\d{9,}(?!\d)", "********", text)
    return text[:2000]


def sanitize_alert_details(value: Any, *, depth: int = 0) -> Any:
    if depth > 5:
        return "[REDACTED]"
    if isinstance(value, dict):
        safe: dict[str, Any] = {}
        for raw_key, raw_value in value.items():
            key = sanitize_alert_text(raw_key)[:100]
            normalized = key.lower().replace("-", "_")
            if any(fragment in normalized for fragment in _FORBIDDEN_DETAIL_KEYS):
                safe[key] = "[REDACTED]"
            else:
                safe[key] = sanitize_alert_details(raw_value, depth=depth + 1)
        return safe
    if isinstance(value, (list, tuple, set)):
        return [sanitize_alert_details(item, depth=depth + 1) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_alert_text(value)


class AlertPayload(BaseModel):
    event_type: str = Field(min_length=1, max_length=100)
    severity: AlertSeverity
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=2000)
    symbol: str | None = Field(default=None, max_length=20)
    trading_mode: str | None = Field(default=None, max_length=20)
    run_id: str | None = Field(default=None, max_length=100)
    strategy_id: str | None = Field(default=None, max_length=100)
    entity_type: str | None = Field(default=None, max_length=50)
    entity_id: str | None = Field(default=None, max_length=100)
    dedupe_key: str | None = Field(default=None, max_length=200)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "event_type",
        "title",
        "message",
        "symbol",
        "trading_mode",
        "run_id",
        "strategy_id",
        "entity_type",
        "entity_id",
        "dedupe_key",
        mode="before",
    )
    @classmethod
    def sanitize_text_fields(cls, value: Any) -> Any:
        if value is None:
            return None
        return sanitize_alert_text(value)

    @field_validator("details", mode="before")
    @classmethod
    def sanitize_details(cls, value: Any) -> dict[str, Any]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            return {"value": sanitize_alert_details(value)}
        return sanitize_alert_details(value)


class AlertDeliveryResult(BaseModel):
    success: bool
    status: AlertStatus
    channel: AlertChannel = AlertChannel.TELEGRAM
    error: str | None = None

    @field_validator("error", mode="before")
    @classmethod
    def sanitize_error(cls, value: Any) -> Any:
        return None if value is None else sanitize_alert_text(value)
