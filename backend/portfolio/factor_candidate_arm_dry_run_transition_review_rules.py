"""P9O review-policy judgment for persisted ARM_DRY_RUN apply evidence."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus,
    ArmDryRunTransitionReview,
    ArmDryRunTransitionReviewDecision,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)


class ArmDryRunTransitionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dispute_overrides_ack: bool = True


def default_arm_dry_run_transition_review_policy() -> (
    ArmDryRunTransitionReviewPolicy
):
    return ArmDryRunTransitionReviewPolicy()


def evaluate_arm_dry_run_transition_status(
    evidence: ArmDryRunTransitionApplyEvidence,
    reviews: list[ArmDryRunTransitionReview],
    *,
    readiness_current_status: NewRolloutReadinessStatus | None = None,
    authorization_revoked_after_apply: bool = False,
    replay_verified: bool = True,
    policy: ArmDryRunTransitionReviewPolicy | None = None,
) -> ArmDryRunTransitionPersistenceStatus:
    if policy is None:
        policy = default_arm_dry_run_transition_review_policy()

    if (
        evidence.status is not ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED
        or not replay_verified
        or readiness_current_status is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED
        or readiness_current_status is None
    ):
        return ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_BLOCKED

    has_dispute = any(
        review.decision is ArmDryRunTransitionReviewDecision.DISPUTE
        for review in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED

    if (
        authorization_revoked_after_apply
        or readiness_current_status
        is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED
    ):
        return ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED

    return ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_TRANSITION_CLOSED
