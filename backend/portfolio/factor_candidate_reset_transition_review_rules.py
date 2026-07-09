"""P9J review-policy judgment for persisted P9I RESET apply evidence."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
    ResetTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus,
    ResetTransitionReview,
    ResetTransitionReviewDecision,
)


class ResetTransitionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # A single post-reset dispute marks the reset close as contested.
    dispute_overrides_ack: bool = True


def default_reset_transition_review_policy() -> ResetTransitionReviewPolicy:
    return ResetTransitionReviewPolicy()


def evaluate_reset_transition_status(
    evidence: ResetTransitionApplyEvidence,
    reviews: list[ResetTransitionReview],
    *,
    policy: ResetTransitionReviewPolicy | None = None,
) -> ResetTransitionPersistenceStatus:
    if policy is None:
        policy = default_reset_transition_review_policy()

    if evidence.status is not ResetTransitionApplyStatus.RESET_APPLIED:
        return ResetTransitionPersistenceStatus.RESET_CLOSE_BLOCKED

    has_dispute = any(r.decision is ResetTransitionReviewDecision.DISPUTE for r in reviews)
    if has_dispute and policy.dispute_overrides_ack:
        return ResetTransitionPersistenceStatus.RESET_CLOSE_DISPUTED

    return ResetTransitionPersistenceStatus.RESET_CYCLE_CLOSED
