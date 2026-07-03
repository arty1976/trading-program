"""P8P typed models for no-submit multi-day shadow rollout aggregation."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
)
from backend.portfolio.factor_engine_validation_models import FactorEngineValidationStatus


CANDIDATE_SHADOW_MULTIDAY_SCHEMA_VERSION = "p8p.v1"


class CandidateShadowMultidayStatus(StrEnum):
    STAGED_ROLLOUT_CANDIDATE = "STAGED_ROLLOUT_CANDIDATE"
    STAGED_ROLLOUT_BLOCKED = "STAGED_ROLLOUT_BLOCKED"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class CandidateShadowMultidayAggregationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    aggregation_id: str | None = Field(default=None, pattern=r"^CSMR-[0-9a-f]{24}$")
    start_date: date
    end_date: date
    min_validation_days: int = Field(default=20, ge=1)
    min_rollout_candidate_ratio: Decimal = Field(default=Decimal("0.8"), ge=0, le=1)
    min_mean_top_n_overlap_ratio: Decimal = Field(default=Decimal("0.7"), ge=0, le=1)
    min_worst_top_n_overlap_ratio: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)
    max_mean_rank_delta: Decimal = Field(default=Decimal("5"), ge=0)
    max_worst_rank_delta: Decimal = Field(default=Decimal("15"), ge=0)
    max_mean_top_n_drift_ratio: Decimal = Field(default=Decimal("0.35"), ge=0, le=1)
    max_worst_top_n_drift_ratio: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)
    max_sector_shift_days_ratio: Decimal = Field(default=Decimal("0.25"), ge=0, le=1)
    max_churn_ratio: Decimal = Field(default=Decimal("0.4"), ge=0, le=1)
    max_outlier_day_ratio: Decimal = Field(default=Decimal("0.15"), ge=0, le=1)
    require_consecutive_days: bool = False
    regime_breakdown_required: bool = False
    sector_breakdown_required: bool = False
    expected_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_window(self) -> "CandidateShadowMultidayAggregationConfig":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class CandidateShadowDailyRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    shadow_validation_id: str = Field(min_length=1, max_length=120)
    source_status: FactorEngineValidationStatus
    rollout_status: CandidateShadowRolloutStatus
    adoption_id: str | None = None
    policy_fingerprint: str | None = None
    candidate_count: int = Field(ge=0)
    changed_symbol_count: int = Field(ge=0)
    top_n: int = Field(ge=1)
    top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    top_n_drift_ratio: Decimal = Field(ge=0, le=1)
    mean_abs_rank_delta: Decimal = Field(ge=0)
    max_abs_rank_delta: Decimal = Field(ge=0)
    mean_abs_score_delta: Decimal = Field(ge=0)
    max_abs_score_delta: Decimal = Field(ge=0)
    sector_shift_count: int | None = Field(default=None, ge=0)
    promoted_count: int = Field(ge=0)
    demoted_count: int = Field(ge=0)
    new_top_n_count: int = Field(ge=0)
    dropped_from_top_n_count: int = Field(ge=0)
    churn_ratio: Decimal = Field(ge=0, le=1)
    is_outlier_day: bool = False
    reason_codes: list[str]

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class CandidateShadowRegimeRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    regime: str = Field(min_length=1, max_length=80)
    day_count: int = Field(gt=0)
    rollout_candidate_ratio: Decimal = Field(ge=0, le=1)
    mean_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    mean_rank_delta: Decimal = Field(ge=0)
    mean_churn_ratio: Decimal = Field(ge=0, le=1)
    outlier_day_ratio: Decimal = Field(ge=0, le=1)


class CandidateShadowSectorRollup(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sector: str = Field(min_length=1, max_length=80)
    day_count: int = Field(gt=0)
    mean_legacy_top_n_count: Decimal = Field(ge=0)
    mean_adopted_top_n_count: Decimal = Field(ge=0)
    mean_count_delta: Decimal
    max_abs_count_delta: int = Field(ge=0)
    shifted_day_ratio: Decimal = Field(ge=0, le=1)


class CandidateShadowMultidayEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    aggregation_id: str = Field(pattern=r"^CSMR-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_SHADOW_MULTIDAY_SCHEMA_VERSION
    status: CandidateShadowMultidayStatus
    start_date: date
    end_date: date
    validation_day_count: int = Field(ge=0)
    rollout_candidate_day_count: int = Field(ge=0)
    rollout_candidate_ratio: Decimal = Field(ge=0, le=1)
    unique_policy_fingerprints: list[str]
    unique_adoption_ids: list[str]
    mean_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    worst_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    mean_rank_delta: Decimal = Field(ge=0)
    worst_rank_delta: Decimal = Field(ge=0)
    mean_score_delta: Decimal = Field(ge=0)
    worst_score_delta: Decimal = Field(ge=0)
    mean_top_n_drift_ratio: Decimal = Field(ge=0, le=1)
    worst_top_n_drift_ratio: Decimal = Field(ge=0, le=1)
    sector_shift_days_ratio: Decimal = Field(ge=0, le=1)
    churn_ratio: Decimal = Field(ge=0, le=1)
    outlier_day_ratio: Decimal = Field(ge=0, le=1)
    daily_rollups: list[CandidateShadowDailyRollup]
    regime_rollups: list[CandidateShadowRegimeRollup]
    sector_rollups: list[CandidateShadowSectorRollup]
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    candidate_ranking_apply_allowed: Literal[False] = False
    target_weight_generation_allowed: Literal[False] = False
    order_intent_generation_allowed: Literal[False] = False
    paper_order_generation_allowed: Literal[False] = False
    oms_draft_generation_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("unique_policy_fingerprints", "unique_adoption_ids", "missing_inputs")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "CandidateShadowMultidayEvidence":
        if self.validation_day_count != len(self.daily_rollups):
            raise ValueError("validation_day_count must match daily_rollups")
        if self.rollout_candidate_day_count > self.validation_day_count:
            raise ValueError("rollout candidate days cannot exceed validation days")
        fingerprint = candidate_shadow_multiday_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("candidate shadow multi-day fingerprint mismatch")
        if self.aggregation_id != "CSMR-" + fingerprint[:24]:
            raise ValueError("candidate shadow multi-day aggregation ID mismatch")
        return self


def candidate_shadow_multiday_fingerprint(
    value: CandidateShadowMultidayEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_SHADOW_MULTIDAY_SCHEMA_VERSION)
    for key in ("aggregation_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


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
