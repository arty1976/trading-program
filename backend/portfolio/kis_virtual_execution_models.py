"""P6K models for the operational one-time KIS virtual read-only execution.

P6K is NOT an order stage.  It wraps the P6J approval-gated actual read-only
smoke with an operational guard (env preflight, approval preflight, one-time
dedupe) and records only safe status/counts/fingerprint.  No raw KIS payload,
account number, token, secret, hashkey, tr_id, or broker_order_id is stored,
and order/signing/cash-order/OMS flags are constrained to false.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.models import assert_portfolio_state_safe


KIS_VIRTUAL_EXECUTION_SCHEMA_VERSION = "p6k.v1"

REAL_MAX_NETWORK_CALLS = 16


class ExecutionStatus(StrEnum):
    PASS = "PASS"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


class ExecutionReason(StrEnum):
    EXECUTION_PASS = "EXECUTION_PASS"
    # gate / blocked reasons (no KIS contact)
    ENV_INVALID = "ENV_INVALID"
    NOT_CONFIRMED = "NOT_CONFIRMED"
    APPROVAL_NOT_GRANTED = "APPROVAL_NOT_GRANTED"
    DUPLICATE_EXECUTION = "DUPLICATE_EXECUTION"
    REPEAT_REASON_REQUIRED = "REPEAT_REASON_REQUIRED"
    # KIS-contacted failure reasons (mirrors P6J)
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_FAILED = "AUTH_FAILED"
    MARKET_CLOSED = "MARKET_CLOSED"
    KIS_RESPONSE_ERROR = "KIS_RESPONSE_ERROR"
    NETWORK_ERROR = "NETWORK_ERROR"
    EMPTY_BALANCE = "EMPTY_BALANCE"
    UNEXPECTED = "UNEXPECTED"


GATE_REASONS = {
    ExecutionReason.ENV_INVALID,
    ExecutionReason.NOT_CONFIRMED,
    ExecutionReason.APPROVAL_NOT_GRANTED,
    ExecutionReason.DUPLICATE_EXECUTION,
    ExecutionReason.REPEAT_REASON_REQUIRED,
}

# Gate reasons that map to "invalid input/env" (CLI exit 3) rather than
# "gate blocked, KIS not contacted" (CLI exit 2).
INVALID_INPUT_REASONS = {
    ExecutionReason.ENV_INVALID,
    ExecutionReason.REPEAT_REASON_REQUIRED,
}


class KisVirtualExecutionResult(BaseModel):
    """Safe evidence of one operational read-only execution attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str = Field(pattern=r"^KVX-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_EXECUTION_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=500)
    confirmed: bool
    allow_repeat: bool
    status: ExecutionStatus
    outcome_reason: ExecutionReason
    reason_codes: list[str] = Field(min_length=1)
    contacted_kis: bool
    credentials_present: bool
    credential_count: int = Field(ge=0)
    p6j_attempt_id: str | None = Field(default=None, pattern=r"^KVA-[0-9a-f]{24}$")
    p6i_record_id: str | None = Field(default=None, pattern=r"^KVS-[0-9a-f]{24}$")
    position_count: int = Field(ge=0)
    open_order_count: int = Field(ge=0)
    network_calls: int = Field(ge=0)
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    executed_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name")
    @classmethod
    def require_operator(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("operator_name is required")
        return normalized

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()

    @field_validator("executed_at")
    @classmethod
    def validate_executed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("executed_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("Execution result requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_result(self) -> "KisVirtualExecutionResult":
        if self.status is ExecutionStatus.PASS:
            if self.outcome_reason is not ExecutionReason.EXECUTION_PASS:
                raise ValueError("PASS execution must carry EXECUTION_PASS")
            if not self.contacted_kis or self.p6j_attempt_id is None:
                raise ValueError("PASS execution must have contacted KIS")
            if self.network_calls < 1:
                raise ValueError("PASS execution requires a read call")
            if self.position_count == 0 and self.open_order_count == 0:
                raise ValueError("PASS execution requires non-empty read evidence")
        elif self.status is ExecutionStatus.FAILED:
            if self.outcome_reason in GATE_REASONS or self.outcome_reason is ExecutionReason.EXECUTION_PASS:
                raise ValueError("FAILED execution requires a KIS failure reason")
            if not self.contacted_kis or self.p6j_attempt_id is None or self.network_calls < 1:
                raise ValueError("FAILED execution must record a read attempt")
            if self.position_count != 0 or self.open_order_count != 0:
                raise ValueError("FAILED execution cannot record balance counts")
        else:  # BLOCKED
            if self.outcome_reason not in GATE_REASONS:
                raise ValueError("BLOCKED execution requires a gate reason")
            if self.contacted_kis or self.network_calls != 0 or self.p6j_attempt_id is not None:
                raise ValueError("BLOCKED execution must not contact KIS")
            if self.p6i_record_id is not None:
                raise ValueError("BLOCKED execution cannot record durable evidence")
        if self.p6i_record_id is not None and self.status is not ExecutionStatus.PASS:
            raise ValueError("Only PASS executions may carry a P6I record id")
        if self.network_calls > REAL_MAX_NETWORK_CALLS:
            raise ValueError("network_calls exceeds the read-only ceiling")
        if not self.confirmed and self.contacted_kis:
            raise ValueError("Unconfirmed execution cannot contact KIS")
        if kis_virtual_execution_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Execution fingerprint mismatch")
        if self.execution_id != "KVX-" + self.output_fingerprint[:24]:
            raise ValueError("Execution ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


def kis_virtual_execution_fingerprint(
    result: KisVirtualExecutionResult | dict[str, Any],
) -> str:
    payload = _payload(result)
    payload.setdefault("schema_version", KIS_VIRTUAL_EXECUTION_SCHEMA_VERSION)
    payload.pop("execution_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("executed_at", None)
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
