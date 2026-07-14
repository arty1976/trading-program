"""P9Q status derivation from fresh source facts and operator reviews."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessObservation,
    ShadowActivationReadinessReview,
    ShadowActivationReadinessReviewDecision,
    ShadowActivationReadinessStatus,
)


class ShadowActivationReadinessReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dispute_overrides_ack: bool = True


def default_shadow_activation_readiness_review_policy() -> (
    ShadowActivationReadinessReviewPolicy
):
    return ShadowActivationReadinessReviewPolicy()


def derive_shadow_activation_readiness_status(
    observation: ShadowActivationReadinessObservation,
    reviews: list[ShadowActivationReadinessReview],
    *,
    policy: ShadowActivationReadinessReviewPolicy | None = None,
) -> ShadowActivationReadinessStatus:
    if policy is None:
        policy = default_shadow_activation_readiness_review_policy()
    if _is_hard_blocked(observation):
        return ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED
    if _is_disputed(observation, reviews, policy=policy):
        return ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_DISPUTED
    if _is_blocked(observation):
        return ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED
    return ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE


def _is_hard_blocked(observation: ShadowActivationReadinessObservation) -> bool:
    return (
        not observation.structural_ok
        or observation.arm_dry_run_close_status is None
        or observation.arm_dry_run_close_status
        is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_BLOCKED
        or not observation.arm_dry_run_replay_verified
        or not observation.authorization_audit_verified
        or not observation.authorization_valid_at_apply
        or observation.authorization_revoked_before_apply
        or not observation.historical_readiness_verified
        or not observation.activation_binding_verified
        or not observation.source_gate_verified
        or not observation.lineage_verified
        or not observation.p9o_p9p_consumption_match
        or observation.p9l_current_status is None
        or observation.p9l_current_status
        is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED
        or observation.observed_activation_state.value != "DRY_RUN_ARMED"
        or observation.observed_output_mode.value != "DRY_RUN"
    )


def _is_blocked(observation: ShadowActivationReadinessObservation) -> bool:
    return (
        not observation.structural_ok
        or observation.arm_dry_run_close_status is None
        or observation.arm_dry_run_close_status
        is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_BLOCKED
        or not observation.arm_dry_run_transition_closed
        or not observation.arm_dry_run_replay_verified
        or not observation.authorization_audit_verified
        or not observation.authorization_valid_at_apply
        or observation.authorization_revoked_before_apply
        or not observation.historical_readiness_verified
        or not observation.activation_binding_verified
        or not observation.source_gate_verified
        or not observation.lineage_verified
        or not observation.p9o_p9p_consumption_match
        or observation.p9l_current_status is None
        or observation.p9l_current_status
        is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED
        or observation.observed_activation_state.value != "DRY_RUN_ARMED"
        or observation.observed_output_mode.value != "DRY_RUN"
    )


def _is_disputed(
    observation: ShadowActivationReadinessObservation,
    reviews: list[ShadowActivationReadinessReview],
    *,
    policy: ShadowActivationReadinessReviewPolicy,
) -> bool:
    has_dispute = any(
        review.decision is ShadowActivationReadinessReviewDecision.DISPUTE
        for review in reviews
    )
    if has_dispute and policy.dispute_overrides_ack:
        return True
    return (
        observation.arm_dry_run_close_status
        is ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_CLOSE_DISPUTED
        or observation.p9l_current_status
        is NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED
        or observation.authorization_revoked_after_apply
    )
