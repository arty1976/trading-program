"""P8S review-policy judgment for P8R candidate canary execution evidence.

The policy classifies a persisted canary execution into one of five statuses.
Even a ``CANARY_REVIEW_CANDIDATE`` grants no authority to replace the production
P5C candidate ranking; ranking application stays blocked at every status.

Status mapping from P8R ``CandidateCanaryExecutionStatus`` to the P8S
persistence status:

* ``FAIL``                    -> ``FAIL``
* ``NOT_READY``               -> ``NOT_READY``   (insufficient observation)
* ``EXECUTION_BLOCKED``       -> ``CANARY_BLOCKED``
* ``CANARY_BREACH_DETECTED``  -> ``CANARY_BLOCKED``
* ``CANARY_OBSERVED`` + no adoption           -> ``REVIEW_ONLY``
* ``CANARY_OBSERVED`` + criteria + APPROVED   -> ``CANARY_REVIEW_CANDIDATE``
* ``CANARY_OBSERVED`` + criteria, no approval -> ``NOT_READY``
* any operator ``REJECTED``   -> ``FAIL`` (override)
"""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision,
)


class CandidateCanaryExecutionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_observation_days: int = Field(default=5, ge=1)
    max_allowed_breached_rule_count: int = Field(default=0, ge=0)
    max_allowed_breached_day_ratio: Decimal = Field(
        default=Decimal("0.2"), ge=Decimal("0"), le=Decimal("1")
    )
    max_allowed_worst_top_n_drift_ratio: Decimal = Field(
        default=Decimal("0.4"), ge=Decimal("0"), le=Decimal("1")
    )
    max_allowed_replay_parity_failures: int = Field(default=0, ge=0)
    require_operator_review: bool = True


def default_canary_execution_review_policy() -> CandidateCanaryExecutionReviewPolicy:
    return CandidateCanaryExecutionReviewPolicy()


def evaluate_canary_execution_status(
    evidence: CandidateScoringCanaryExecutionEvidence,
    reviews: list[CandidateCanaryExecutionReview],
    *,
    policy: CandidateCanaryExecutionReviewPolicy | None = None,
) -> CandidateCanaryExecutionPersistenceStatus:
    if policy is None:
        policy = default_canary_execution_review_policy()

    if evidence.status is CandidateCanaryExecutionStatus.FAIL:
        return CandidateCanaryExecutionPersistenceStatus.FAIL

    if any(
        r.decision is CandidateCanaryExecutionReviewDecision.REJECTED for r in reviews
    ):
        return CandidateCanaryExecutionPersistenceStatus.FAIL

    if evidence.status in (
        CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED,
        CandidateCanaryExecutionStatus.EXECUTION_BLOCKED,
    ):
        return CandidateCanaryExecutionPersistenceStatus.CANARY_BLOCKED

    if evidence.status is CandidateCanaryExecutionStatus.NOT_READY:
        return CandidateCanaryExecutionPersistenceStatus.NOT_READY

    if evidence.status is not CandidateCanaryExecutionStatus.CANARY_OBSERVED:
        return CandidateCanaryExecutionPersistenceStatus.FAIL

    # A canary that never adopted a candidate has nothing to promote: it is a
    # legacy-only observation, informational review only.
    if evidence.adoption_id is None:
        return CandidateCanaryExecutionPersistenceStatus.REVIEW_ONLY

    if not _passes_execution_checks(evidence, policy):
        return CandidateCanaryExecutionPersistenceStatus.CANARY_BLOCKED

    if policy.require_operator_review and not any(
        r.decision is CandidateCanaryExecutionReviewDecision.APPROVED for r in reviews
    ):
        return CandidateCanaryExecutionPersistenceStatus.NOT_READY

    return CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE


def _passes_execution_checks(
    evidence: CandidateScoringCanaryExecutionEvidence,
    policy: CandidateCanaryExecutionReviewPolicy,
) -> bool:
    if evidence.observation_day_count < policy.min_observation_days:
        return False

    if evidence.replay_parity_failure_count > policy.max_allowed_replay_parity_failures:
        return False

    if evidence.breach_day_ratio > policy.max_allowed_breached_day_ratio:
        return False

    breached_rule_count = sum(
        1
        for rule in evidence.aggregate_rollback_rule_summary
        if rule.breach_count > 0
    )
    if breached_rule_count > policy.max_allowed_breached_rule_count:
        return False

    worst_drift = Decimal("1") - evidence.worst_top_n_overlap_ratio
    if worst_drift > policy.max_allowed_worst_top_n_drift_ratio:
        return False

    return True
