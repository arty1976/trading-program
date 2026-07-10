"""P9L readiness-status derivation from fresh source facts and operator reviews.

One deterministic convention, shared by the record-time builder and the read-time
re-evaluation so a stored readiness row is never trusted on its baked-in status:

* a hard source structural / replay / binding failure, a blocked upstream close, an
  ungranted authorization, an authorization invalid at P9I apply time, or live P8U
  drift -> ``NEW_ROLLOUT_READINESS_BLOCKED``;
* an explicit operator DISPUTE, a disputed upstream close, or a post-evidence RESET
  authorization REJECT / WITHDRAW -> ``NEW_ROLLOUT_READINESS_DISPUTED``;
* otherwise -> ``NEW_ROLLOUT_READY_CANDIDATE``.

A RESET authorization that expired only after a valid P9I application does not by
itself block or dispute readiness.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessObservation,
    NewRolloutReadinessReview,
    NewRolloutReadinessReviewDecision,
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus,
)


class NewRolloutReadinessReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # A single operator DISPUTE marks the readiness candidate as contested.
    dispute_overrides_ack: bool = True


def default_new_rollout_readiness_review_policy() -> NewRolloutReadinessReviewPolicy:
    return NewRolloutReadinessReviewPolicy()


def derive_new_rollout_readiness_status(
    observation: NewRolloutReadinessObservation,
    reviews: list[NewRolloutReadinessReview],
    *,
    policy: NewRolloutReadinessReviewPolicy | None = None,
) -> NewRolloutReadinessStatus:
    if policy is None:
        policy = default_new_rollout_readiness_review_policy()

    if _is_blocked(observation):
        return NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED

    if _is_disputed(observation, reviews, policy=policy):
        return NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED

    return NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE


def _is_blocked(observation: NewRolloutReadinessObservation) -> bool:
    return (
        not observation.structural_ok
        or not observation.activation_binding_verified
        or not observation.reset_replay_verified
        or not observation.rollback_close_replay_verified
        or not observation.authorization_snapshot_verified
        or not observation.authorization_granted
        or not observation.authorization_valid_at_apply
        or observation.reset_cycle_status
        is ResetTransitionPersistenceStatus.RESET_CLOSE_BLOCKED
        or observation.rollback_chain_close_status
        is ConfirmTransitionPersistenceStatus.CLOSE_BLOCKED
    )


def _is_disputed(
    observation: NewRolloutReadinessObservation,
    reviews: list[NewRolloutReadinessReview],
    *,
    policy: NewRolloutReadinessReviewPolicy,
) -> bool:
    has_dispute = any(
        review.decision is NewRolloutReadinessReviewDecision.DISPUTE for review in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return True
    return (
        observation.authorization_revoked_after_evidence
        or observation.reset_cycle_status
        is ResetTransitionPersistenceStatus.RESET_CLOSE_DISPUTED
        or observation.rollback_chain_close_status
        is ConfirmTransitionPersistenceStatus.CLOSE_DISPUTED
    )
