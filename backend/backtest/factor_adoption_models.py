"""P8L durable factor-comparison review and policy-adoption models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.backtest.factor_comparison_models import (
    FactorIcRow,
    FactorScoringComparisonEvidence,
    SeedComparisonResult,
)
from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    factor_scoring_policy_fingerprint,
)
from backend.paper_trading.ledger_models import paper_fingerprint


FACTOR_ADOPTION_SCHEMA_VERSION = "p8l.v1"


class FactorComparisonReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class FactorComparisonPersistenceStatus(StrEnum):
    ADOPTION_CANDIDATE = "ADOPTION_CANDIDATE"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class FactorComparisonReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^FSCR-[0-9a-f]{24}$")
    schema_version: str = FACTOR_ADOPTION_SCHEMA_VERSION
    comparison_id: str = Field(pattern=r"^FSC-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: FactorComparisonReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    _normalize_text = field_validator("operator_name", "reason")(
        lambda value: _required_text(value)
    )
    _aware_time = field_validator("reviewed_at")(lambda value: _aware(value))

    @model_validator(mode="after")
    def validate_identifier(self) -> "FactorComparisonReview":
        if self.review_id != "FSCR-" + factor_review_fingerprint(self)[:24]:
            raise ValueError("factor comparison review ID mismatch")
        return self


class FactorScoringAdoption(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    schema_version: str = FACTOR_ADOPTION_SCHEMA_VERSION
    comparison_id: str = Field(pattern=r"^FSC-[0-9a-f]{24}$")
    policy_version: str = Field(min_length=1, max_length=120)
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: FactorScoringPolicy
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    adopted_at: datetime

    _normalize_text = field_validator("operator_name", "reason")(
        lambda value: _required_text(value)
    )
    _aware_time = field_validator("adopted_at")(lambda value: _aware(value))

    @model_validator(mode="after")
    def validate_adoption(self) -> "FactorScoringAdoption":
        if self.policy.policy_version != self.policy_version:
            raise ValueError("factor scoring adoption policy version mismatch")
        if factor_scoring_policy_fingerprint(self.policy) != self.policy_fingerprint:
            raise ValueError("factor scoring adoption policy fingerprint mismatch")
        if self.adoption_id != "FSA-" + factor_adoption_fingerprint(self)[:24]:
            raise ValueError("factor scoring adoption ID mismatch")
        return self


class AdoptionRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revocation_id: str = Field(pattern=r"^FSAK-[0-9a-f]{24}$")
    schema_version: str = FACTOR_ADOPTION_SCHEMA_VERSION
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    revoked_at: datetime

    _normalize_text = field_validator("operator_name", "reason")(
        lambda value: _required_text(value)
    )
    _aware_time = field_validator("revoked_at")(lambda value: _aware(value))

    @model_validator(mode="after")
    def validate_identifier(self) -> "AdoptionRevocation":
        if self.revocation_id != "FSAK-" + adoption_revocation_fingerprint(self)[:24]:
            raise ValueError("factor scoring adoption revocation ID mismatch")
        return self


class StoredFactorComparison(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: FactorScoringComparisonEvidence
    reviews: list[FactorComparisonReview] = Field(default_factory=list)
    adoptions: list[FactorScoringAdoption] = Field(default_factory=list)
    revocations: list[AdoptionRevocation] = Field(default_factory=list)
    comparison_status: FactorComparisonPersistenceStatus
    persisted_at: datetime


class FactorComparisonPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    comparison_id: str = Field(pattern=r"^FSC-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


class AdoptionReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    adoption: FactorScoringAdoption
    stored: bool
    idempotent: bool


class RevocationReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revocation: AdoptionRevocation
    stored: bool
    idempotent: bool


class ActiveAdoptionResolution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    resolved: bool
    as_of: datetime
    reason: str
    adoption_id: str | None = None
    comparison_id: str | None = None
    policy_version: str | None = None
    policy_fingerprint: str | None = None
    adopted_at: datetime | None = None
    order_submission_allowed: bool = False


def comparison_columns(evidence: FactorScoringComparisonEvidence) -> dict[str, Any]:
    return {
        "comparison_id": evidence.comparison_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "config_fingerprint": evidence.config_fingerprint,
        "baseline_policy_fingerprint": evidence.baseline_policy_fingerprint,
        "improved_policy_fingerprint": evidence.improved_policy_fingerprint,
        "dataset_config_fingerprint": evidence.dataset_config_fingerprint,
        "output_fingerprint": evidence.output_fingerprint,
        "seed_count": evidence.seed_count,
        "improved_seed_count": evidence.improved_seed_count,
        "improved_seed_ratio": _text(evidence.improved_seed_ratio),
        "mean_oos_sharpe_delta": _text(evidence.mean_oos_sharpe_delta),
        "mean_rank_ic_delta": _text(evidence.mean_rank_ic_delta),
    }


def seed_result_columns(result: SeedComparisonResult) -> dict[str, Any]:
    return {
        "seed": result.seed,
        "dataset_fingerprint": result.dataset_fingerprint,
        "baseline_walkforward_id": result.baseline_walkforward_id,
        "improved_walkforward_id": result.improved_walkforward_id,
        "oos_sharpe_delta": _text(result.oos_sharpe_delta),
        "rank_ic_delta": _text(result.rank_ic_delta),
        "baseline_oos_positive_ratio": _text(result.baseline_oos_positive_ratio),
        "improved_oos_positive_ratio": _text(result.improved_oos_positive_ratio),
        "baseline_fragile_axis_count": result.baseline_fragile_axis_count,
        "improved_fragile_axis_count": result.improved_fragile_axis_count,
        "improved": result.improved,
    }


def factor_ic_columns(row: FactorIcRow) -> dict[str, Any]:
    return {
        "factor_name": row.factor_name,
        "mean_rank_ic": _text(row.mean_rank_ic),
        "baseline_weight": _text(row.baseline_weight),
        "improved_weight": _text(row.improved_weight),
        "valid_days": row.valid_days,
    }


def comparison_storage_payload(
    evidence: FactorScoringComparisonEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def comparison_from_storage_payload(
    payload: dict[str, Any],
) -> FactorScoringComparisonEvidence:
    return FactorScoringComparisonEvidence.model_validate(_jsonable(dict(payload)))


def policy_storage_payload(policy: FactorScoringPolicy) -> dict[str, Any]:
    return policy.model_dump(mode="json")


def policy_from_storage_payload(payload: dict[str, Any]) -> FactorScoringPolicy:
    return FactorScoringPolicy.model_validate(_jsonable(dict(payload)))


def factor_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "review_id")


def factor_adoption_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "adoption_id")


def adoption_revocation_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "revocation_id")


def _event_fingerprint(value: BaseModel | dict[str, Any], identifier: str) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", FACTOR_ADOPTION_SCHEMA_VERSION)
    payload.pop(identifier, None)
    return paper_fingerprint(payload)


def _required_text(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError("operator_name and reason are required")
    return normalized


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value


def _text(value: Any) -> str:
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


# Explicit stage-named aliases keep the public API parallel with P8I/P8D.
factor_comparison_storage_payload = comparison_storage_payload
factor_comparison_from_storage_payload = comparison_from_storage_payload
factor_comparison_review_fingerprint = factor_review_fingerprint
factor_scoring_adoption_fingerprint = factor_adoption_fingerprint
factor_scoring_adoption_revocation_fingerprint = adoption_revocation_fingerprint
