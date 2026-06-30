"""P6J models for the approval-gated ACTUAL KIS virtual read-only smoke.

This module records a *single* real KIS virtual read-only attempt that is only
permitted when an operator-approved P6I evidence exists and the operator passes
an explicit confirmation.  Every result carries only safe counts/status/
fingerprint; no raw broker payload, account number, token, secret, hashkey,
tr_id, or broker_order_id is ever stored, and order/signing/cash-order/OMS
flags are constrained to false.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.models import assert_portfolio_state_safe


KIS_VIRTUAL_ACTUAL_SMOKE_SCHEMA_VERSION = "p6j.v1"

REAL_MAX_NETWORK_CALLS = 16


class ActualSmokeStatus(StrEnum):
    PASS = "PASS"
    FAILED = "FAILED"


class ActualSmokeFailureReason(StrEnum):
    NOT_CONFIRMED = "NOT_CONFIRMED"
    APPROVAL_NOT_GRANTED = "APPROVAL_NOT_GRANTED"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILED = "AUTH_FAILED"
    MARKET_CLOSED = "MARKET_CLOSED"
    EMPTY_BALANCE = "EMPTY_BALANCE"
    KIS_RESPONSE_ERROR = "KIS_RESPONSE_ERROR"
    NETWORK_ERROR = "NETWORK_ERROR"
    UNEXPECTED = "UNEXPECTED"


# Gate failures never contact KIS; everything else implies a real read attempt.
_GATE_REASONS = {
    ActualSmokeFailureReason.NOT_CONFIRMED,
    ActualSmokeFailureReason.APPROVAL_NOT_GRANTED,
}


class KisVirtualActualSmokeResult(BaseModel):
    """Safe evidence of one approval-gated actual KIS virtual read-only attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attempt_id: str = Field(pattern=r"^KVA-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ACTUAL_SMOKE_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    approved_smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    readiness_pack_id: str = Field(pattern=r"^PEP-[0-9a-f]{24}$")
    readiness_decision_id: str | None = Field(default=None, pattern=r"^PVR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    confirmed: bool
    contacted_kis: bool
    status: ActualSmokeStatus
    failure_reason: ActualSmokeFailureReason | None = None
    position_count: int = Field(ge=0)
    open_order_count: int = Field(ge=0)
    network_calls: int = Field(ge=0)
    source_query_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    checked_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name")
    @classmethod
    def require_operator(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("operator_name is required")
        return normalized

    @field_validator("checked_at")
    @classmethod
    def validate_checked_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("checked_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_result(self) -> "KisVirtualActualSmokeResult":
        if self.status is ActualSmokeStatus.PASS:
            if self.failure_reason is not None:
                raise ValueError("PASS attempt cannot carry a failure reason")
            if not self.contacted_kis:
                raise ValueError("PASS attempt must have contacted KIS")
            if self.network_calls < 1:
                raise ValueError("PASS attempt requires at least one read call")
            if self.position_count == 0 and self.open_order_count == 0:
                raise ValueError("PASS attempt requires non-empty read evidence")
        else:
            if self.failure_reason is None:
                raise ValueError("FAILED attempt requires a failure reason")
            if self.position_count != 0 or self.open_order_count != 0:
                raise ValueError("FAILED attempt cannot record balance counts")
            if self.failure_reason in _GATE_REASONS:
                if self.contacted_kis or self.network_calls != 0:
                    raise ValueError("Gate failure must not contact KIS")
            else:
                if not self.contacted_kis or self.network_calls < 1:
                    raise ValueError("KIS failure must record a read attempt")
        if self.network_calls > REAL_MAX_NETWORK_CALLS:
            raise ValueError("network_calls exceeds the read-only ceiling")
        if not self.confirmed and self.contacted_kis:
            raise ValueError("Unconfirmed attempt cannot contact KIS")
        if kis_virtual_actual_smoke_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Actual smoke fingerprint mismatch")
        if self.attempt_id != "KVA-" + self.output_fingerprint[:24]:
            raise ValueError("Actual smoke attempt ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


def kis_virtual_actual_smoke_fingerprint(
    result: KisVirtualActualSmokeResult | dict[str, Any],
) -> str:
    payload = _payload(result)
    payload.setdefault("schema_version", KIS_VIRTUAL_ACTUAL_SMOKE_SCHEMA_VERSION)
    payload.pop("attempt_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("checked_at", None)
    return paper_fingerprint(payload)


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
