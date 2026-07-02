"""P8F durable pre-trade risk evaluation review and lifecycle models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    CandidateOrderDraft,
    KisVirtualPretradeRiskEvidence,
    PretradeCheckResult,
)


KIS_VIRTUAL_PRETRADE_RISK_PERSISTENCE_SCHEMA_VERSION = "p8f.v1"


class PretradeRiskReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class PretradeRiskPersistenceStatus(StrEnum):
    EXECUTION_REVIEW_CANDIDATE = "EXECUTION_REVIEW_CANDIDATE"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class PretradeRiskReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^PRER-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_PRETRADE_RISK_PERSISTENCE_SCHEMA_VERSION
    evaluation_id: str = Field(pattern=r"^PRE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: PretradeRiskReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "PretradeRiskReview":
        expected = "PRER-" + pretrade_risk_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("pre-trade risk review ID mismatch")
        return self


class StoredPretradeRiskEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualPretradeRiskEvidence
    reviews: list[PretradeRiskReview] = Field(default_factory=list)
    evaluation_status: PretradeRiskPersistenceStatus
    persisted_at: datetime


class PretradeRiskPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation_id: str = Field(pattern=r"^PRE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


def pretrade_risk_storage_payload(
    evidence: KisVirtualPretradeRiskEvidence,
) -> dict[str, Any]:
    """Return a replayable, secret-free JSON payload for the evaluation evidence."""
    return evidence.model_dump(mode="json")


def pretrade_risk_from_storage_payload(
    payload: dict[str, Any],
) -> KisVirtualPretradeRiskEvidence:
    return KisVirtualPretradeRiskEvidence.model_validate(_jsonable(dict(payload)))


def pretrade_risk_candidate_columns(
    draft: CandidateOrderDraft,
) -> dict[str, Any]:
    return {
        "internal_order_id": draft.internal_order_id,
        "client_intent_ref": draft.client_intent_ref,
        "symbol": draft.symbol,
        "side": draft.side.value,
        "quantity": int(draft.quantity),
        "limit_price_krw": _decimal_text(draft.limit_price_krw),
        "notional_krw": _decimal_text(draft.notional_krw),
        "sector": draft.sector,
        "strategy_id": draft.strategy_id,
        "draft_fingerprint": draft.draft_fingerprint,
        "submitted": draft.submitted,
    }


def pretrade_risk_check_columns(
    result: PretradeCheckResult,
) -> dict[str, Any]:
    return {
        "check_name": result.check_name,
        "evaluated": result.evaluated,
        "passed": result.passed,
        "missing_context": result.missing_context,
        "reason_code": result.reason_code,
        "detail": result.detail,
    }


def pretrade_risk_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", KIS_VIRTUAL_PRETRADE_RISK_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def _decimal_text(value: Any) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
