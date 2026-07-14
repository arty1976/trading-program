"""P9O fail-closed ARM_DRY_RUN transition persistence contracts."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_arm_dry_run_transition_contracts import (
    assert_arm_dry_run_transition_apply_safe,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
    arm_dry_run_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ARM_DRY_RUN_CARRY_THROUGH_KEYS,
    ArmDryRunTransitionPersistenceStatus,
    StoredArmDryRunTransitionApply,
    authorization_revocation_after_apply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_review_rules import (
    ArmDryRunTransitionReviewPolicy,
    evaluate_arm_dry_run_transition_status,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_action_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    derive_new_rollout_start_authorization_state,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationLifecycle,
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_gate_ready,
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


class ArmDryRunTransitionPersistenceContractError(RuntimeError):
    """Raised when persisted P9O ARM_DRY_RUN evidence is unsafe."""


def assert_arm_dry_run_transition_persistable(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    try:
        assert_arm_dry_run_transition_apply_safe(evidence)
        validated = ArmDryRunTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_APPLY_EVIDENCE_UNSAFE"
        ) from exc
    if arm_dry_run_transition_apply_fingerprint(validated) != validated.output_fingerprint:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_APPLY_FINGERPRINT_MISMATCH"
        )


def assert_arm_dry_run_carry_through_complete(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    prefixes = {
        "authorization_id": "NSAE-",
        "readiness_id": "NRRE-",
        "reset_apply_id": "RSTE-",
        "reset_authorization_id": "RSAE-",
        "rollback_close_id": "CTAE-",
        "confirm_authorization_id": "CFAE-",
        "confirm_candidate_id": "CRCC-",
        "rollback_apply_id": "RTAE-",
        "request_authorization_id": "RRAE-",
        "monitoring_candidate_id": "DMRC-",
        "summary_id": "CDMS-",
        "source_reset_transition_id": "CRAT-",
        "source_confirm_transition_id": "CRAT-",
        "adoption_id": "FSA-",
    }
    for key in ARM_DRY_RUN_CARRY_THROUGH_KEYS:
        value = getattr(evidence, key, None)
        if not value or not value.startswith(prefixes[key]):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_CARRY_THROUGH_INCOMPLETE"
            )
    if evidence.source_gate_id is not None and not evidence.source_gate_id.startswith(
        "CRRG-"
    ):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_CARRY_THROUGH_INCOMPLETE"
        )


def assert_transition_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not lineage:
        raise ArmDryRunTransitionPersistenceContractError("P9O_TRANSITION_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_TRANSITION_LINEAGE_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_TRANSITION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise ArmDryRunTransitionPersistenceContractError(
                    "P9O_TRANSITION_LINEAGE_CHAIN_BROKEN"
                )
        elif (
            transition.previous_transition_id != previous.transition_id
            or transition.from_state is not previous.to_state
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_TRANSITION_LINEAGE_CHAIN_BROKEN"
            )
        previous = transition


def authorization_prefix_at_apply(
    evidence: ArmDryRunTransitionApplyEvidence,
    lineage: list[NewRolloutStartAuthorizationActionEvidence],
) -> list[NewRolloutStartAuthorizationActionEvidence]:
    cutoff = evidence.applied_at or evidence.evaluated_at
    return [action for action in lineage if action.operator_action.recorded_at <= cutoff]


def assert_authorization_lineage_valid(
    lineage: list[NewRolloutStartAuthorizationActionEvidence],
    evidence: ArmDryRunTransitionApplyEvidence,
) -> None:
    if not lineage:
        raise ArmDryRunTransitionPersistenceContractError("P9O_AUTHORIZATION_LINEAGE_EMPTY")
    previous: NewRolloutStartAuthorizationActionEvidence | None = None
    approved_operators: set[str] = set()
    for index, action in enumerate(lineage):
        try:
            assert_new_rollout_start_authorization_action_safe(action)
        except Exception as exc:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_AUTHORIZATION_LINEAGE_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if action.previous_action_id is not None:
                raise ArmDryRunTransitionPersistenceContractError(
                    "P9O_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
                )
        elif action.previous_action_id != previous.action_id:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if (
            action.readiness_id != evidence.readiness_id
            or action.readiness_fingerprint != evidence.readiness_fingerprint
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_AUTHORIZATION_READINESS_BINDING_MISMATCH"
            )
        if action.operator_action.action is NewRolloutStartAuthorizationAction.APPROVE:
            operator_name = action.operator_action.operator_name
            if operator_name in approved_operators:
                raise ArmDryRunTransitionPersistenceContractError(
                    "P9O_AUTHORIZATION_DUPLICATE_APPROVER"
                )
            approved_operators.add(operator_name)
        previous = action

    prefix = authorization_prefix_at_apply(evidence, lineage)
    state_at_apply = derive_new_rollout_start_authorization_state(prefix)
    approvers = sorted(set(state_at_apply.approver_names))
    if len(approvers) != 2 or approvers != evidence.approver_ids:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_AUTHORIZATION_APPROVER_SET_MISMATCH"
        )
    if evidence.transition_applied and evidence.applier_operator_name not in approvers:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_APPLIER_NOT_AUTHORIZATION_APPROVER"
        )
    if state_at_apply.lifecycle is not NewRolloutStartAuthorizationLifecycle.AUTHORIZED:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_AUTHORIZATION_NOT_AUTHORIZED_AT_APPLY"
        )
    if evidence.transition_applied and not (
        evidence.authorization_still_authorized
        and evidence.authorization_within_ttl
        and evidence.authorization_journal_replay_verified
    ):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_APPLIED_AUTHORIZATION_NOT_FRESH"
        )


def assert_apply_binding_valid(
    evidence: ArmDryRunTransitionApplyEvidence,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[NewRolloutStartAuthorizationActionEvidence],
) -> None:
    assert_arm_dry_run_carry_through_complete(evidence)
    assert_transition_lineage_valid(transition_lineage)
    assert_authorization_lineage_valid(authorization_lineage, evidence)
    head = transition_lineage[-1]

    if evidence.transition_applied:
        if head.transition_id != evidence.applied_transition_id:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_APPLIED_TRANSITION_BINDING_MISMATCH"
            )
        if head.action is not RankingActivationAction.ARM_DRY_RUN:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_APPLIED_ACTION_MISMATCH"
            )
        if (
            head.from_state is not RankingRolloutActivationState.DISABLED
            or head.to_state is not RankingRolloutActivationState.DRY_RUN_ARMED
            or head.output_mode is not RankingRolloutOutputMode.DRY_RUN
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_APPLIED_STATE_MISMATCH"
            )
        if head.previous_transition_id != evidence.source_reset_transition_id:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_RESET_HEAD_BINDING_MISMATCH"
            )
        if len(transition_lineage) < 2:
            raise ArmDryRunTransitionPersistenceContractError("P9O_RESET_HEAD_MISSING")
        reset_head = transition_lineage[-2]
        _assert_reset_head(evidence, reset_head)
        if evidence.observed_pre_apply_head != reset_head.transition_id:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_OBSERVED_HEAD_BINDING_MISMATCH"
            )
        if (
            evidence.resulting_activation_state
            is not RankingRolloutActivationState.DRY_RUN_ARMED
            or evidence.resulting_output_mode is not RankingRolloutOutputMode.DRY_RUN
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_RESULTING_STATE_MISMATCH"
            )
    else:
        if evidence.applied_transition_id is not None:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_BLOCKED_APPLY_HAS_TRANSITION"
            )
        if head.to_state is not evidence.observed_pre_apply_state:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_OBSERVED_STATE_BINDING_MISMATCH"
            )
        if head.output_mode is not evidence.observed_pre_apply_output_mode:
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_OBSERVED_OUTPUT_MODE_BINDING_MISMATCH"
            )
        if evidence.observed_pre_apply_head and head.transition_id != (
            evidence.observed_pre_apply_head
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_OBSERVED_HEAD_BINDING_MISMATCH"
            )


def assert_source_gate_binding_valid(
    evidence: ArmDryRunTransitionApplyEvidence,
    source_gate: CandidateRankingRolloutGateEvidence | None,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not evidence.transition_applied:
        return
    if source_gate is None:
        raise ArmDryRunTransitionPersistenceContractError("P9O_SOURCE_GATE_REQUIRED")
    try:
        assert_ranking_activation_gate_ready(source_gate)
    except Exception as exc:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_GATE_UNSAFE"
        ) from exc

    reset_head = transition_lineage[-2]
    arm_head = transition_lineage[-1]
    checks = (
        source_gate.gate_id == evidence.source_gate_id,
        source_gate.gate_id == reset_head.source_gate_id,
        source_gate.gate_id == arm_head.source_gate_id,
        source_gate.output_fingerprint == evidence.source_gate_fingerprint,
        source_gate.output_fingerprint == reset_head.source_gate_fingerprint,
        source_gate.output_fingerprint == arm_head.source_gate_fingerprint,
        source_gate.adoption_id == evidence.adoption_id,
        source_gate.adoption_id == reset_head.adoption_id,
        source_gate.adoption_id == arm_head.adoption_id,
        source_gate.policy_fingerprint == reset_head.policy_fingerprint,
        source_gate.policy_fingerprint == arm_head.policy_fingerprint,
    )
    if not all(checks):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_GATE_BINDING_MISMATCH"
        )


def assert_readiness_carry_through_valid(
    evidence: ArmDryRunTransitionApplyEvidence,
    stored_readiness: StoredNewRolloutReadiness | None,
) -> None:
    if stored_readiness is None:
        raise ArmDryRunTransitionPersistenceContractError("P9O_READINESS_NOT_FOUND")
    readiness = stored_readiness.evidence
    checks = (
        readiness.readiness_id == evidence.readiness_id,
        readiness.output_fingerprint == evidence.readiness_fingerprint,
        readiness.reset_apply_id == evidence.reset_apply_id,
        readiness.reset_authorization_id == evidence.reset_authorization_id,
        readiness.rollback_close_id == evidence.rollback_close_id,
        readiness.confirm_authorization_id == evidence.confirm_authorization_id,
        readiness.confirm_candidate_id == evidence.confirm_candidate_id,
        readiness.rollback_apply_id == evidence.rollback_apply_id,
        readiness.request_authorization_id == evidence.request_authorization_id,
        readiness.monitoring_candidate_id == evidence.monitoring_candidate_id,
        readiness.summary_id == evidence.summary_id,
        readiness.reset_transition_id == evidence.source_reset_transition_id,
        readiness.confirm_transition_id == evidence.source_confirm_transition_id,
        readiness.adoption_id == evidence.adoption_id,
        readiness.source_gate_id == evidence.source_gate_id,
    )
    if not all(checks):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_READINESS_CARRY_THROUGH_MISMATCH"
        )
    if evidence.transition_applied:
        if (
            readiness.readiness_status
            is not NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
            or not readiness.new_rollout_ready_candidate
        ):
            raise ArmDryRunTransitionPersistenceContractError(
                "P9O_READINESS_NOT_READY_AT_APPLY"
            )


def assert_authorization_snapshot_valid(
    evidence: ArmDryRunTransitionApplyEvidence,
    stored_readiness: StoredNewRolloutReadiness,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[NewRolloutStartAuthorizationActionEvidence],
) -> None:
    if not evidence.transition_applied:
        return
    prefix = authorization_prefix_at_apply(evidence, authorization_lineage)
    state_at_apply = derive_new_rollout_start_authorization_state(prefix)
    pre_apply_lineage = transition_lineage[:-1]
    reconstructed = evaluate_new_rollout_start_authorization(
        stored_readiness,
        journal_state=state_at_apply,
        activation_lineage=pre_apply_lineage,
        now=evidence.evaluated_at,
    )
    if (
        reconstructed.status
        is not NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
        or reconstructed.authorization_id != evidence.authorization_id
        or reconstructed.output_fingerprint != evidence.authorization_fingerprint
    ):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_AUTHORIZATION_SNAPSHOT_MISMATCH"
        )


def evaluate_arm_dry_run_transition_persistence_status(
    evidence: ArmDryRunTransitionApplyEvidence,
    stored: StoredArmDryRunTransitionApply,
    *,
    policy: ArmDryRunTransitionReviewPolicy | None = None,
) -> ArmDryRunTransitionPersistenceStatus:
    return evaluate_arm_dry_run_transition_status(
        evidence,
        stored.reviews,
        readiness_current_status=stored.readiness_current_status,
        authorization_revoked_after_apply=stored.authorization_revoked_after_apply,
        policy=policy,
    )


def assert_arm_dry_run_transition_closed(
    stored: StoredArmDryRunTransitionApply,
    *,
    policy: ArmDryRunTransitionReviewPolicy | None = None,
) -> None:
    assert_arm_dry_run_transition_persistable(stored.evidence)
    revoked, _action_id, _action_type = authorization_revocation_after_apply(
        stored.evidence, stored.authorization_lineage
    )
    status = evaluate_arm_dry_run_transition_status(
        stored.evidence,
        stored.reviews,
        readiness_current_status=stored.readiness_current_status,
        authorization_revoked_after_apply=revoked,
        policy=policy,
    )
    if stored.evidence_status is not status:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_LIFECYCLE_STATUS_MISMATCH"
        )
    if status is not ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_TRANSITION_CLOSED:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_ARM_DRY_RUN_TRANSITION_NOT_CLOSED"
        )
    assert_apply_binding_valid(
        stored.evidence, stored.transition_lineage, stored.authorization_lineage
    )


def _assert_reset_head(
    evidence: ArmDryRunTransitionApplyEvidence,
    reset_head: RankingRolloutActivationTransitionEvidence,
) -> None:
    if reset_head.transition_id != evidence.source_reset_transition_id:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_RESET_TRANSITION_MISMATCH"
        )
    if reset_head.action is not RankingActivationAction.RESET:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_RESET_ACTION_MISMATCH"
        )
    if reset_head.previous_transition_id != evidence.source_confirm_transition_id:
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_CONFIRM_TRANSITION_MISMATCH"
        )
    if (
        reset_head.to_state is not RankingRolloutActivationState.DISABLED
        or reset_head.output_mode is not RankingRolloutOutputMode.NONE
    ):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_SOURCE_RESET_STATE_MISMATCH"
        )
    if (
        evidence.observed_pre_apply_state is not RankingRolloutActivationState.DISABLED
        or evidence.observed_pre_apply_output_mode is not RankingRolloutOutputMode.NONE
        or not evidence.source_state_ok
        or not evidence.head_is_reset
        or not evidence.previous_is_confirm_rollback
    ):
        raise ArmDryRunTransitionPersistenceContractError(
            "P9O_PRE_APPLY_SOURCE_STATE_MISMATCH"
        )


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ArmDryRunTransitionPersistenceContractError("P9O_TIME_NOT_AWARE")
