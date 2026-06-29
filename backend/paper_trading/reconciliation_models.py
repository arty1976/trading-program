"""P6B reconciliation, invariant-audit, and deterministic replay schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    assert_paper_ledger_safe,
    paper_fingerprint,
)


PAPER_RECONCILIATION_SCHEMA_VERSION = "p6b.v1"


class ReconciliationStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class InvariantCode(StrEnum):
    LEDGER_FINGERPRINT_MISMATCH = "LEDGER_FINGERPRINT_MISMATCH"
    PNL_FINGERPRINT_MISMATCH = "PNL_FINGERPRINT_MISMATCH"
    PNL_LEDGER_MISMATCH = "PNL_LEDGER_MISMATCH"
    DUPLICATE_ORDER_ID = "DUPLICATE_ORDER_ID"
    DUPLICATE_FILL_ID = "DUPLICATE_FILL_ID"
    ORPHAN_FILL = "ORPHAN_FILL"
    FILL_ORDER_MISMATCH = "FILL_ORDER_MISMATCH"
    FILL_SEQUENCE_INVALID = "FILL_SEQUENCE_INVALID"
    FILL_ID_MISMATCH = "FILL_ID_MISMATCH"
    OVERFILL = "OVERFILL"
    ORDER_QUANTITY_MISMATCH = "ORDER_QUANTITY_MISMATCH"
    ORDER_STATUS_INVALID = "ORDER_STATUS_INVALID"
    ORDER_AGGREGATE_MISMATCH = "ORDER_AGGREGATE_MISMATCH"
    NEGATIVE_CASH = "NEGATIVE_CASH"
    CASH_MISMATCH = "CASH_MISMATCH"
    NEGATIVE_POSITION = "NEGATIVE_POSITION"
    POSITION_MISMATCH = "POSITION_MISMATCH"
    COST_MISMATCH = "COST_MISMATCH"
    REALIZED_PNL_MISMATCH = "REALIZED_PNL_MISMATCH"
    UNREALIZED_PNL_MISMATCH = "UNREALIZED_PNL_MISMATCH"
    PNL_MISMATCH = "PNL_MISMATCH"
    NETWORK_CALLS_NOT_ZERO = "NETWORK_CALLS_NOT_ZERO"
    OMS_SUBMIT_ATTEMPTED = "OMS_SUBMIT_ATTEMPTED"
    REPLAY_FINGERPRINT_MISMATCH = "REPLAY_FINGERPRINT_MISMATCH"
    REPLAY_BUILD_FAILED = "REPLAY_BUILD_FAILED"


class InvariantFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: InvariantCode
    entity_id: str | None = Field(default=None, max_length=160)
    expected: str | None = Field(default=None, max_length=240)
    actual: str | None = Field(default=None, max_length=240)
    detail: str = Field(min_length=1, max_length=500)

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class InvariantAudit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audit_id: str = Field(pattern=r"^INV-[0-9a-f]{24}$")
    schema_version: str = PAPER_RECONCILIATION_SCHEMA_VERSION
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    as_of_date: date
    created_at: datetime
    status: ReconciliationStatus
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    pnl_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    checked_order_count: int = Field(ge=0)
    checked_fill_count: int = Field(ge=0)
    checked_position_count: int = Field(ge=0)
    findings: list[InvariantFinding]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Invariant audit time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_audit(self) -> "InvariantAudit":
        if self.status is ReconciliationStatus.PASS and self.findings:
            raise ValueError("PASS invariant audit cannot contain findings")
        if self.status is ReconciliationStatus.FAIL and not self.findings:
            raise ValueError("FAIL invariant audit requires findings")
        if invariant_audit_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Invariant audit fingerprint mismatch")
        if self.audit_id != "INV-" + self.output_fingerprint[:24]:
            raise ValueError("Invariant audit ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class ReplayAudit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    replay_id: str = Field(pattern=r"^RPL-[0-9a-f]{24}$")
    schema_version: str = PAPER_RECONCILIATION_SCHEMA_VERSION
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    created_at: datetime
    status: ReconciliationStatus
    source_ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_pnl_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_pnl_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_event_count: int = Field(ge=0)
    reason_codes: list[InvariantCode]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Replay audit time must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[InvariantCode]) -> list[InvariantCode]:
        return sorted(set(value), key=lambda item: item.value)

    @model_validator(mode="after")
    def validate_replay(self) -> "ReplayAudit":
        if self.status is ReconciliationStatus.PASS:
            if self.reason_codes:
                raise ValueError("PASS replay cannot contain reason codes")
            if (
                self.source_ledger_fingerprint != self.replay_ledger_fingerprint
                or self.source_pnl_fingerprint != self.replay_pnl_fingerprint
            ):
                raise ValueError("PASS replay fingerprints must match")
        elif not self.reason_codes:
            raise ValueError("FAIL replay requires reason codes")
        if replay_audit_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Replay audit fingerprint mismatch")
        if self.replay_id != "RPL-" + self.output_fingerprint[:24]:
            raise ValueError("Replay audit ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class PaperReconciliationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reconciliation_id: str = Field(pattern=r"^REC-[0-9a-f]{24}$")
    schema_version: str = PAPER_RECONCILIATION_SCHEMA_VERSION
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    created_at: datetime
    status: ReconciliationStatus
    invariant_audit: InvariantAudit
    replay_audit: ReplayAudit
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Reconciliation time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_result(self) -> "PaperReconciliationResult":
        expected_status = (
            ReconciliationStatus.PASS
            if self.invariant_audit.status is ReconciliationStatus.PASS
            and self.replay_audit.status is ReconciliationStatus.PASS
            else ReconciliationStatus.FAIL
        )
        if self.status is not expected_status:
            raise ValueError("Reconciliation status does not match audits")
        if reconciliation_result_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Reconciliation result fingerprint mismatch")
        if self.reconciliation_id != "REC-" + self.output_fingerprint[:24]:
            raise ValueError("Reconciliation ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def invariant_audit_fingerprint(audit: InvariantAudit | dict[str, Any]) -> str:
    payload = _payload(audit)
    for key in ("audit_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def replay_audit_fingerprint(audit: ReplayAudit | dict[str, Any]) -> str:
    payload = _payload(audit)
    for key in ("replay_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def reconciliation_result_fingerprint(
    result: PaperReconciliationResult | dict[str, Any],
) -> str:
    payload = _payload(result)
    for key in ("reconciliation_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else dict(value)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_RECONCILIATION_SCHEMA_VERSION)
    return payload


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
