"""P7A KIS virtual order boundary models (no-submit, fail-closed).

P7A defines and validates a single *virtual* order intent and records a
boundary decision.  It NEVER submits an order and never contacts an order,
hashkey, signing, cash-order, or OMS endpoint.  Order intents legitimately
carry quantity/limit_price, so this module uses an order-specific safety
scanner that still blocks secrets, account numbers, tokens, hashkeys, tr_ids,
broker_order_ids, and raw broker payloads.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.data.collector_manifest import (
    CollectorManifestSecurityError,
    assert_secret_free,
)


KIS_VIRTUAL_ORDER_SCHEMA_VERSION = "p7a.v1"

ORDER_SUBMISSION_DISABLED_CODE = "ORDER_SUBMISSION_DISABLED"


_FORBIDDEN_ORDER_KEY_RE = re.compile(
    r"(?:^broker[_-]?order[_-]?id$|^client[_-]?order[_-]?id$|"
    r"hashkey|^tr[_-]?id$|app[_-]?secret|"
    r"raw[_-]?(?:broker|kis|response|payload|data)|"
    r"(?:broker|kis)[_-]?raw)",
    re.IGNORECASE,
)


def assert_virtual_order_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, broker order ids, hashkeys, tr_ids, and raw payloads.

    Unlike the portfolio scanner this permits the controlled order fields
    (quantity, limit_price) that a typed virtual order intent must carry.
    """
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _FORBIDDEN_ORDER_KEY_RE.search(key_text):
                raise ValueError(f"Forbidden virtual-order field at {path}.{key_text}")
            assert_virtual_order_safe(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_virtual_order_safe(item, path=f"{path}[{index}]")
    try:
        assert_secret_free(value, path=path)
    except CollectorManifestSecurityError as exc:
        raise ValueError(f"Secret field is forbidden: {exc}") from exc


class VirtualOrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class VirtualOrderBoundaryStatus(StrEnum):
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"


class VirtualOrderReasonCode(StrEnum):
    ORDER_SUBMISSION_DISABLED = "ORDER_SUBMISSION_DISABLED"
    SUBMISSION_BOUNDARY_CLOSED = "SUBMISSION_BOUNDARY_CLOSED"
    SCHEMA_INVALID = "SCHEMA_INVALID"
    NOTIONAL_MISMATCH = "NOTIONAL_MISMATCH"
    INSUFFICIENT_CASH = "INSUFFICIENT_CASH"
    POSITION_UNAVAILABLE = "POSITION_UNAVAILABLE"
    POSITION_LIMIT_EXCEEDED = "POSITION_LIMIT_EXCEEDED"
    PENDING_CONFLICT = "PENDING_CONFLICT"
    NOTIONAL_LIMIT_EXCEEDED = "NOTIONAL_LIMIT_EXCEEDED"
    STATE_NOT_PASS = "STATE_NOT_PASS"
    LIVE_ORDER_FLAG_DETECTED = "LIVE_ORDER_FLAG_DETECTED"


class VirtualOrderIntent(BaseModel):
    """A typed, submission-free virtual order intent (no broker identifiers)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: VirtualOrderSide
    quantity: int = Field(gt=0)
    limit_price_krw: Decimal = Field(gt=0)
    intended_notional_krw: Decimal = Field(gt=0)
    time_in_force: Literal["DAY"] = "DAY"

    @model_validator(mode="after")
    def validate_intent(self) -> "VirtualOrderIntent":
        expected = (self.limit_price_krw * self.quantity)
        if self.intended_notional_krw != expected:
            raise ValueError("intended_notional_krw must equal limit_price_krw * quantity")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class VirtualOrderBoundaryDecision(BaseModel):
    """Fail-closed boundary verdict; submission is always blocked in P7A."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str = Field(pattern=r"^VOB-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: VirtualOrderSide
    quantity: int = Field(gt=0)
    limit_price_krw: Decimal = Field(gt=0)
    intended_notional_krw: Decimal = Field(gt=0)
    intent_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    portfolio_snapshot_id: str | None = Field(default=None, max_length=120)
    portfolio_output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    status: VirtualOrderBoundaryStatus
    reason_codes: list[str] = Field(min_length=1)
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    decided_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("decided_at")
    @classmethod
    def validate_decided_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("decided_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("Boundary decision requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_decision(self) -> "VirtualOrderBoundaryDecision":
        if self.intended_notional_krw != self.limit_price_krw * self.quantity:
            raise ValueError("intended_notional_krw must equal limit_price_krw * quantity")
        if self.status is VirtualOrderBoundaryStatus.BLOCKED:
            if ORDER_SUBMISSION_DISABLED_CODE not in self.reason_codes:
                raise ValueError("BLOCKED decision requires ORDER_SUBMISSION_DISABLED")
        else:  # REJECTED
            if ORDER_SUBMISSION_DISABLED_CODE in self.reason_codes:
                raise ValueError("REJECTED decision cannot claim ORDER_SUBMISSION_DISABLED")
        if virtual_order_decision_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Boundary decision fingerprint mismatch")
        if self.decision_id != "VOB-" + self.output_fingerprint[:24]:
            raise ValueError("Boundary decision ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


def virtual_order_intent_fingerprint(intent: VirtualOrderIntent | dict[str, Any]) -> str:
    payload = _payload(intent)
    return _sha256(payload)


def virtual_order_decision_fingerprint(
    decision: VirtualOrderBoundaryDecision | dict[str, Any],
) -> str:
    payload = _payload(decision)
    payload.setdefault("schema_version", KIS_VIRTUAL_ORDER_SCHEMA_VERSION)
    payload.pop("decision_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("decided_at", None)
    return _sha256(payload)


def _sha256(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="json") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
