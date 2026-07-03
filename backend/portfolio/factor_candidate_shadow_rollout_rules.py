"""P8O deterministic rollout-review policy evaluation."""

from __future__ import annotations

from decimal import Decimal

from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    CandidateShadowRolloutPolicy,
    CandidateShadowRolloutStatus,
    candidate_shadow_summary_columns,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)


def evaluate_candidate_shadow_rollout(
    evidence: FactorCandidateShadowEvidence,
    reviews: list[CandidateShadowReview],
    policy: CandidateShadowRolloutPolicy,
) -> tuple[CandidateShadowRolloutStatus, list[str]]:
    if any(review.decision is CandidateShadowReviewDecision.REJECTED for review in reviews):
        return CandidateShadowRolloutStatus.FAIL, ["P8O_REVIEW_REJECTED"]
    if evidence.status in (
        FactorEngineValidationStatus.NOT_READY,
        FactorEngineValidationStatus.FAIL,
    ):
        return CandidateShadowRolloutStatus.FAIL, ["P8O_SOURCE_NOT_ROLLOUT_READY"]
    if evidence.status is FactorEngineValidationStatus.LEGACY_USED:
        return CandidateShadowRolloutStatus.REVIEW_ONLY, ["P8O_LEGACY_REVIEW_ONLY"]
    if evidence.status is not FactorEngineValidationStatus.SHADOW_VALIDATED:
        return CandidateShadowRolloutStatus.FAIL, ["P8O_SOURCE_NOT_ROLLOUT_READY"]

    columns = candidate_shadow_summary_columns(evidence)
    failures: list[str] = []
    overlap = _decimal(columns["top_n_overlap_ratio"])
    mean_rank = _decimal(columns["mean_abs_rank_delta"])
    max_rank = columns["max_abs_rank_delta"]
    sector_shift_count = columns["sector_shift_count"]
    if overlap is None or overlap < policy.min_top_n_overlap_ratio:
        failures.append("P8O_TOP_N_OVERLAP_BELOW_MINIMUM")
    if overlap is None or Decimal("1") - overlap > policy.max_allowed_top_n_drift_ratio:
        failures.append("P8O_TOP_N_DRIFT_ABOVE_MAXIMUM")
    if mean_rank is None or mean_rank > policy.max_allowed_mean_rank_delta:
        failures.append("P8O_MEAN_RANK_DELTA_ABOVE_MAXIMUM")
    if max_rank is None or max_rank > policy.max_allowed_max_rank_delta:
        failures.append("P8O_MAX_RANK_DELTA_ABOVE_MAXIMUM")
    if sector_shift_count is None:
        if not policy.allow_sector_shift_without_sector_data:
            failures.append("P8O_SECTOR_DATA_REQUIRED")
    elif sector_shift_count > policy.max_allowed_sector_shift_count:
        failures.append("P8O_SECTOR_SHIFT_ABOVE_MAXIMUM")
    if failures:
        return CandidateShadowRolloutStatus.ROLLOUT_BLOCKED, sorted(set(failures))

    approved = any(
        review.decision is CandidateShadowReviewDecision.APPROVED for review in reviews
    )
    if policy.require_operator_review and not approved:
        return CandidateShadowRolloutStatus.NOT_READY, ["P8O_REVIEW_REQUIRED"]
    return CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE, [
        "P8O_ROLLOUT_CRITERIA_PASSED",
        "P8O_ROLLOUT_REVIEW_CANDIDATE",
    ]


def _decimal(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)
