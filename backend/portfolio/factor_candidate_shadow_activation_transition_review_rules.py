"""P9T review-policy judgment for a persisted ACTIVATE_SHADOW apply.

Structural corruption is BLOCKED. Operator judgment and post-apply revocation are
DISPUTED. The two are never conflated, and neither erases the P8U CRAT.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
    ShadowActivationTransitionReview,
    ShadowActivationTransitionReviewDecision,
)


class ShadowActivationTransitionReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dispute_overrides_ack: bool = True


def default_shadow_activation_transition_review_policy() -> (
    ShadowActivationTransitionReviewPolicy
):
    return ShadowActivationTransitionReviewPolicy()


def derive_shadow_activation_close_status(
    evidence: ShadowActivationTransitionApplyEvidence,
    reviews: list[ShadowActivationTransitionReview],
    *,
    readiness_current_status: ShadowActivationReadinessStatus | None = None,
    authorization_revoked_after_apply: bool = False,
    replay_verified: bool = True,
    live_chain_consistent: bool = True,
    policy: ShadowActivationTransitionReviewPolicy | None = None,
) -> ShadowActivationTransitionPersistenceStatus:
    if policy is None:
        policy = default_shadow_activation_transition_review_policy()

    # BLOCKED: the historical fact itself cannot be independently reproduced.
    if (
        evidence.status
        is not ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
        or not replay_verified
        or not live_chain_consistent
        or readiness_current_status is None
        or readiness_current_status
        is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED
    ):
        return (
            ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED
        )

    # DISPUTE wins over ACK, but never over a block.
    has_dispute = any(
        review.decision is ShadowActivationTransitionReviewDecision.DISPUTE
        for review in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return (
            ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED
        )

    if (
        authorization_revoked_after_apply
        or readiness_current_status
        is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_DISPUTED
    ):
        return (
            ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED
        )

    # A post-apply TTL expiry is informational: the apply was valid when it happened.
    return (
        ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
    )
