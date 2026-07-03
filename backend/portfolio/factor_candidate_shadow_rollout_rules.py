"""P8O rollout policy judgment for candidate shadow validation evidence."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    shadow_validation_columns,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)


class CandidateShadowRolloutPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_allowed_top_n_drift_ratio: Decimal = Field(
        default=Decimal("0.4"), ge=Decimal("0"), le=Decimal("1")
    )
    max_allowed_mean_rank_delta: Decimal = Field(
        default=Decimal("5"), ge=Decimal("0")
    )
    max_allowed_max_rank_delta: int = Field(default=10, ge=0)
    max_allowed_sector_shift_count: int = Field(default=3, ge=0)
    min_top_n_overlap_ratio: Decimal = Field(
        default=Decimal("0.6"), ge=Decimal("0"), le=Decimal("1")
    )
    allow_sector_shift_without_sector_data: bool = False
    require_operator_review: bool = True


def default_rollout_policy() -> CandidateShadowRolloutPolicy:
    return CandidateShadowRolloutPolicy()


def evaluate_rollout_status(
    evidence: FactorCandidateShadowEvidence,
    reviews: list[CandidateShadowReview],
    *,
    policy: CandidateShadowRolloutPolicy | None = None,
) -> CandidateShadowPersistenceStatus:
    if policy is None:
        policy = default_rollout_policy()

    if evidence.status in (
        FactorEngineValidationStatus.NOT_READY,
        FactorEngineValidationStatus.FAIL,
    ):
        return CandidateShadowPersistenceStatus.FAIL

    if any(
        r.decision is CandidateShadowReviewDecision.REJECTED for r in reviews
    ):
        return CandidateShadowPersistenceStatus.FAIL

    if evidence.status is FactorEngineValidationStatus.LEGACY_USED:
        return CandidateShadowPersistenceStatus.REVIEW_ONLY

    if evidence.status is not FactorEngineValidationStatus.SHADOW_VALIDATED:
        return CandidateShadowPersistenceStatus.FAIL

    columns = shadow_validation_columns(evidence)
    if not _passes_rollout_checks(columns, policy):
        return CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED

    if policy.require_operator_review and not any(
        r.decision is CandidateShadowReviewDecision.APPROVED for r in reviews
    ):
        return CandidateShadowPersistenceStatus.NOT_READY

    return CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE


def _passes_rollout_checks(
    columns: dict, policy: CandidateShadowRolloutPolicy
) -> bool:
    overlap_ratio = columns.get("top_n_overlap_ratio")
    if overlap_ratio is not None:
        if Decimal(overlap_ratio) < policy.min_top_n_overlap_ratio:
            return False
    else:
        return False

    drift_ratio = _top_n_drift_ratio(columns)
    if drift_ratio is not None and drift_ratio > policy.max_allowed_top_n_drift_ratio:
        return False

    mean_rank_delta = columns.get("mean_abs_rank_delta")
    if mean_rank_delta is not None:
        if Decimal(mean_rank_delta) > policy.max_allowed_mean_rank_delta:
            return False

    max_rank_delta = columns.get("max_abs_rank_delta")
    if max_rank_delta is not None:
        if max_rank_delta > policy.max_allowed_max_rank_delta:
            return False

    sector_shift_count = columns.get("sector_shift_count")
    if sector_shift_count is not None:
        if sector_shift_count > policy.max_allowed_sector_shift_count:
            return False
    elif not policy.allow_sector_shift_without_sector_data:
        return False

    return True


def _top_n_drift_ratio(columns: dict) -> Decimal | None:
    overlap = columns.get("top_n_overlap_count")
    top_n = columns.get("top_n")
    if overlap is None or top_n is None or top_n == 0:
        return None
    return Decimal(1) - Decimal(overlap) / Decimal(top_n)
