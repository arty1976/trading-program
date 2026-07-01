"""P7H paper-run operator review and promotion evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperRunStatus,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KIS_VIRTUAL_PAPER_PROMOTION_SCHEMA_VERSION = "p7h.v1"


class PaperRunReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class PaperRunPromotionStatus(StrEnum):
    READY = "READY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class PaperRunPromotionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^VPRV-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_PAPER_PROMOTION_SCHEMA_VERSION
    paper_run_id: str = Field(pattern=r"^VPR-[0-9a-f]{24}$")
    execution_plan_id: str = Field(pattern=r"^VXP-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: PaperRunReviewDecision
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
    def validate_review(self) -> "PaperRunPromotionReview":
        fingerprint = paper_run_promotion_review_fingerprint(self)
        if self.review_id != "VPRV-" + fingerprint[:24]:
            raise ValueError("paper run review ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class PaperRunPromotionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    promotion_id: str = Field(pattern=r"^VPP-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_PAPER_PROMOTION_SCHEMA_VERSION
    paper_run_id: str = Field(pattern=r"^VPR-[0-9a-f]{24}$")
    execution_plan_id: str = Field(pattern=r"^VXP-[0-9a-f]{24}$")
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    status: PaperRunPromotionStatus
    paper_run_status: BatchPaperRunStatus
    item_count: int = Field(gt=0)
    executed_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    total_cash_impact_krw: Decimal
    total_position_delta: dict[str, int]
    ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(min_length=1)
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    created_at: datetime

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("created_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "PaperRunPromotionEvidence":
        if self.ledger_fingerprint != self.replay_fingerprint:
            raise ValueError("promotion ledger/replay fingerprint mismatch")
        if self.status is PaperRunPromotionStatus.READY:
            if self.paper_run_status is not BatchPaperRunStatus.COMPLETED:
                raise ValueError("READY promotion requires COMPLETED paper run")
            if self.failed_count or self.skipped_count:
                raise ValueError("READY promotion cannot contain failed/skipped items")
            if self.executed_count != self.item_count:
                raise ValueError("READY promotion requires every item to execute")
        fingerprint = paper_run_promotion_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("paper run promotion fingerprint mismatch")
        if self.promotion_id != "VPP-" + fingerprint[:24]:
            raise ValueError("paper run promotion ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class StoredPaperRunPromotion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: PaperRunPromotionEvidence
    reviews: list[PaperRunPromotionReview] = Field(default_factory=list)
    persisted_at: datetime

    @field_validator("persisted_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("persisted_at must be timezone-aware")
        return value


class PaperRunPromotionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    promotion_id: str = Field(pattern=r"^VPP-[0-9a-f]{24}$")
    paper_run_id: str = Field(pattern=r"^VPR-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: PaperRunPromotionStatus
    stored: bool
    idempotent: bool


def paper_run_promotion_review_fingerprint(
    value: PaperRunPromotionReview | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_PAPER_PROMOTION_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def paper_run_promotion_fingerprint(
    value: PaperRunPromotionEvidence | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_PAPER_PROMOTION_SCHEMA_VERSION)
    for key in ("promotion_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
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
        return format(value.normalize(), "f")
    return value
