"""P7J durable multi-run readiness review and lifecycle models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    PaperRunReadinessInput,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KIS_VIRTUAL_MULTIRUN_PERSISTENCE_SCHEMA_VERSION = "p7j.v1"


class MultirunReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class MultirunPersistenceStatus(StrEnum):
    READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW = (
        "READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW"
    )
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"
    REVOKED = "REVOKED"
    SUPERSEDED = "SUPERSEDED"


class MultirunReadinessReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^MVRV-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_MULTIRUN_PERSISTENCE_SCHEMA_VERSION
    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: MultirunReviewDecision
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
    def validate_identifier(self) -> "MultirunReadinessReview":
        expected = "MVRV-" + multirun_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("multi-run review ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class MultirunReadinessRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revocation_id: str = Field(pattern=r"^MVRK-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_MULTIRUN_PERSISTENCE_SCHEMA_VERSION
    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    revoked_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("revoked_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("revoked_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "MultirunReadinessRevocation":
        expected = "MVRK-" + multirun_revocation_fingerprint(self)[:24]
        if self.revocation_id != expected:
            raise ValueError("multi-run revocation ID mismatch")
        return self


class MultirunReadinessSupersession(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    supersession_id: str = Field(pattern=r"^MVRS-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_MULTIRUN_PERSISTENCE_SCHEMA_VERSION
    old_readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    new_readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    superseded_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("superseded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("superseded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "MultirunReadinessSupersession":
        if self.old_readiness_id == self.new_readiness_id:
            raise ValueError("readiness cannot supersede itself")
        expected = "MVRS-" + multirun_supersession_fingerprint(self)[:24]
        if self.supersession_id != expected:
            raise ValueError("multi-run supersession ID mismatch")
        return self


class StoredMultirunReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualMultirunReadinessEvidence
    run_companions: list[PaperRunReadinessInput]
    reviews: list[MultirunReadinessReview] = Field(default_factory=list)
    revocations: list[MultirunReadinessRevocation] = Field(default_factory=list)
    superseded_by: MultirunReadinessSupersession | None = None
    supersedes: list[MultirunReadinessSupersession] = Field(default_factory=list)
    readiness_status: MultirunPersistenceStatus
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    persisted_at: datetime


class MultirunReadinessPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


def multirun_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "review_id")


def multirun_revocation_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "revocation_id")


def multirun_supersession_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "supersession_id")


def multirun_policy_fingerprint(evidence: KisVirtualMultirunReadinessEvidence) -> str:
    return paper_fingerprint(evidence.policy.model_dump(mode="json"))


def multirun_metrics_fingerprint(evidence: KisVirtualMultirunReadinessEvidence) -> str:
    return paper_fingerprint(evidence.metrics.model_dump(mode="json"))


def _event_fingerprint(value: BaseModel | dict[str, Any], identifier: str) -> str:
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else _jsonable(dict(value))
    payload.setdefault("schema_version", KIS_VIRTUAL_MULTIRUN_PERSISTENCE_SCHEMA_VERSION)
    payload.pop(identifier, None)
    return paper_fingerprint(payload)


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
