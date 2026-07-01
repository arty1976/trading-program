"""P7E persistence, review, and replay-audit domain models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KIS_VIRTUAL_ORDER_BATCH_PERSISTENCE_SCHEMA_VERSION = "p7e.v1"


class BatchReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class BatchPersistenceReadiness(StrEnum):
    READY = "READY"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"
    UNSAFE = "UNSAFE"


class BatchReplayStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class VirtualOrderBatchReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^VBREV-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_BATCH_PERSISTENCE_SCHEMA_VERSION
    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: BatchReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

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
    def validate_review(self) -> "VirtualOrderBatchReview":
        if virtual_order_batch_review_fingerprint(self) != self.output_fingerprint:
            raise ValueError("batch review fingerprint mismatch")
        if self.review_id != "VBREV-" + self.output_fingerprint[:24]:
            raise ValueError("batch review ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class VirtualOrderBatchReplayAudit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    audit_id: str = Field(pattern=r"^VBRA-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_BATCH_PERSISTENCE_SCHEMA_VERSION
    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    status: BatchReplayStatus
    expected_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    actual_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    impact_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_count_expected: int = Field(gt=0)
    item_count_actual: int = Field(gt=0)
    reason_codes: list[str] = Field(min_length=1)
    checked_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("checked_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("checked_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_audit(self) -> "VirtualOrderBatchReplayAudit":
        matched = (
            self.expected_output_fingerprint == self.actual_output_fingerprint
            and self.impact_fingerprint == self.replay_fingerprint
            and self.item_count_expected == self.item_count_actual
        )
        if (self.status is BatchReplayStatus.PASS) != matched:
            raise ValueError("replay audit status/evidence mismatch")
        if virtual_order_batch_replay_audit_fingerprint(self) != self.output_fingerprint:
            raise ValueError("replay audit fingerprint mismatch")
        if self.audit_id != "VBRA-" + self.output_fingerprint[:24]:
            raise ValueError("replay audit ID mismatch")
        return self


class StoredVirtualOrderBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch: VirtualOrderBatch
    reviews: list[VirtualOrderBatchReview] = Field(default_factory=list)
    replay_audit: VirtualOrderBatchReplayAudit
    persisted_at: datetime

    @field_validator("persisted_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("persisted_at must be timezone-aware")
        return value

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class VirtualOrderBatchPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    item_count: int = Field(gt=0)
    stored: bool
    idempotent: bool


def virtual_order_batch_review_fingerprint(
    value: VirtualOrderBatchReview | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_ORDER_BATCH_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def virtual_order_batch_replay_audit_fingerprint(
    value: VirtualOrderBatchReplayAudit | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_ORDER_BATCH_PERSISTENCE_SCHEMA_VERSION)
    for key in ("audit_id", "output_fingerprint", "checked_at"):
        payload.pop(key, None)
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
        return format(value.normalize(), "f")
    return value
