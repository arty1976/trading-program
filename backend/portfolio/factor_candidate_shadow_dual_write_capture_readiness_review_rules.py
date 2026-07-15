"""P9U readiness status derivation.

Priority is strict: a structural block wins over everything, then an operator DISPUTE
wins over an ACK, then a surfaced source dispute. A clean readiness candidate requires
a currently-clean P9T close, live P8U still ``SHADOW_ACTIVE`` at the exact P9S CRAT,
verified governance / gate / policy bindings, validated capture prerequisites, and no
dispute. An ACK never turns a blocked evidence ready and is not capture authorization.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    CAPTURE_READINESS_VERIFICATION_KEYS,
    ShadowDualWriteCaptureReadinessObservation,
    ShadowDualWriteCaptureReadinessReview,
    ShadowDualWriteCaptureReadinessReviewDecision,
    ShadowDualWriteCaptureReadinessStatus,
)


class ShadowDualWriteCaptureReadinessReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dispute_overrides_ack: bool = True


def default_shadow_dual_write_capture_readiness_review_policy() -> (
    ShadowDualWriteCaptureReadinessReviewPolicy
):
    return ShadowDualWriteCaptureReadinessReviewPolicy()


def observation_structurally_ready(
    observation: ShadowDualWriteCaptureReadinessObservation,
) -> bool:
    """The full 'not blocked' gate: every verification true and shadow live now."""
    if observation.live_fork_detected:
        return False
    if not (
        observation.applied_transition_is_current_head
        and observation.shadow_currently_active
        and observation.live_lineage_descends_from_transition
    ):
        return False
    return all(
        getattr(observation, key) for key in CAPTURE_READINESS_VERIFICATION_KEYS
    )


def derive_shadow_dual_write_capture_readiness_status(
    observation: ShadowDualWriteCaptureReadinessObservation,
    reviews: list[ShadowDualWriteCaptureReadinessReview],
    *,
    policy: ShadowDualWriteCaptureReadinessReviewPolicy | None = None,
) -> ShadowDualWriteCaptureReadinessStatus:
    if policy is None:
        policy = default_shadow_dual_write_capture_readiness_review_policy()

    # BLOCKED: the readiness condition cannot be independently reproduced.
    if not observation_structurally_ready(observation):
        return (
            ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_BLOCKED
        )

    # DISPUTE wins over ACK, but never over a block.
    has_dispute = any(
        review.decision is ShadowDualWriteCaptureReadinessReviewDecision.DISPUTE
        for review in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return (
            ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_DISPUTED
        )

    if observation.source_disputed:
        return (
            ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_DISPUTED
        )

    return ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
