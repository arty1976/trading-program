"""P6I domain models for durable KIS virtual read-only evidence + audit.

These pydantic models sit between the P6H smoke result / P5G portfolio
snapshot and the append-only DB tables.  No model carries a raw broker
payload, account number, token, secret, hashkey, tr_id, or broker_order_id;
:func:`assert_portfolio_state_safe` rejects them fail-closed.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.models import (
    PortfolioStateStatus,
    assert_portfolio_state_safe,
)


KIS_VIRTUAL_EVIDENCE_SCHEMA_VERSION = "p6i.v1"


class OperatorDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class KisVirtualReadinessOutcome(StrEnum):
    READY = "READY"
    MISSING_REVIEW = "MISSING_REVIEW"
    REJECTED = "REJECTED"
    UNSAFE = "UNSAFE"


class KisVirtualPortfolioStateEvidence(BaseModel):
    """Redacted P5G portfolio-state evidence linked to a smoke result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_id: str = Field(pattern=r"^KVE-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_EVIDENCE_SCHEMA_VERSION
    smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    portfolio_snapshot_id: str = Field(min_length=1, max_length=120)
    portfolio_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: PortfolioStateStatus
    as_of_date: date
    cash_weight: Decimal = Field(ge=0, le=1)
    position_count: int = Field(ge=0)
    pending_order_count: int = Field(ge=0)
    state_reason_codes: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("state_reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_evidence(self) -> "KisVirtualPortfolioStateEvidence":
        if self.status is not PortfolioStateStatus.PASS:
            raise ValueError("Portfolio state evidence requires PASS status")
        if kis_virtual_state_evidence_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Portfolio state evidence fingerprint mismatch")
        if self.evidence_id != "KVE-" + self.output_fingerprint[:24]:
            raise ValueError("Portfolio state evidence ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


class KisVirtualOperatorReview(BaseModel):
    """Append-only operator approval/rejection of a smoke result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^KVR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_EVIDENCE_SCHEMA_VERSION
    smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: OperatorDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name", "reason")
    @classmethod
    def require_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("operator_name and reason are required")
        return normalized

    @field_validator("reviewed_at")
    @classmethod
    def validate_reviewed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_review(self) -> "KisVirtualOperatorReview":
        if kis_virtual_operator_review_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Operator review fingerprint mismatch")
        if self.review_id != "KVR-" + self.output_fingerprint[:24]:
            raise ValueError("Operator review ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


class StoredKisVirtualEvidence(BaseModel):
    """Composite read view of a persisted smoke run plus its audit trail."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    readiness_pack_id: str = Field(pattern=r"^PEP-[0-9a-f]{24}$")
    readiness_decision_id: str | None = Field(default=None, pattern=r"^PVR-[0-9a-f]{24}$")
    status: str
    mode: str
    source: str
    smoke_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    cash_count: int = Field(ge=0)
    position_count: int = Field(ge=0)
    pending_order_count: int = Field(ge=0)
    network_calls: int = Field(ge=0)
    portfolio_evidence: KisVirtualPortfolioStateEvidence | None = None
    reviews: list[KisVirtualOperatorReview] = Field(default_factory=list)
    created_at: datetime

    def approved_reviews(self) -> list[KisVirtualOperatorReview]:
        return [r for r in self.reviews if r.decision is OperatorDecision.APPROVED]

    def rejected_reviews(self) -> list[KisVirtualOperatorReview]:
        return [r for r in self.reviews if r.decision is OperatorDecision.REJECTED]

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


class KisVirtualEvidenceReceipt(BaseModel):
    """Result of recording a smoke run (append-only / idempotent)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    smoke_result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    smoke_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    stored: bool
    idempotent: bool
    evidence_id: str | None = Field(default=None, pattern=r"^KVE-[0-9a-f]{24}$")


def kis_virtual_state_evidence_fingerprint(
    evidence: KisVirtualPortfolioStateEvidence | dict[str, Any],
) -> str:
    payload = _payload(evidence)
    payload.setdefault("schema_version", KIS_VIRTUAL_EVIDENCE_SCHEMA_VERSION)
    payload.pop("evidence_id", None)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def kis_virtual_operator_review_fingerprint(
    review: KisVirtualOperatorReview | dict[str, Any],
) -> str:
    payload = _payload(review)
    payload.setdefault("schema_version", KIS_VIRTUAL_EVIDENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    payload.pop("output_fingerprint", None)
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
