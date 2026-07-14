"""P9P fail-closed contracts for persisted P9M authorization evidence."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    StoredArmDryRunTransitionApply,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_action_safe,
    assert_new_rollout_start_authorization_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    derive_new_rollout_start_authorization_state,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationLifecycle,
    new_rollout_start_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationPersistenceStatus,
    StoredNewRolloutStartAuthorization,
    expected_expires_at,
    is_new_rollout_start_authorization_granted,
    new_rollout_start_authorization_false_flags,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_review_rules import (
    evaluate_new_rollout_start_authorization_status,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


class NewRolloutStartAuthorizationPersistenceContractError(RuntimeError):
    """Raised when persisted P9P authorization evidence is unsafe/inconsistent."""


def assert_new_rollout_start_authorization_persistable(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> None:
    try:
        assert_new_rollout_start_authorization_safe(evidence)
        validated = NewRolloutStartAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_AUTHORIZATION_EVIDENCE_UNSAFE"
        ) from exc
    if (
        new_rollout_start_authorization_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_AUTHORIZATION_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        value for value in new_rollout_start_authorization_false_flags(evidence).values()
    ):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_NO_EXECUTION_VIOLATION"
        )


def assert_action_chain_valid(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
) -> None:
    previous: NewRolloutStartAuthorizationActionEvidence | None = None
    approvers: list[str] = []
    terminal = False
    for index, action in enumerate(actions):
        if terminal:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTION_AFTER_TERMINAL"
            )
        try:
            assert_new_rollout_start_authorization_action_safe(action)
        except Exception as exc:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTION_CHAIN_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTION_SEQUENCE_MISMATCH"
            )
        if previous is None:
            if action.previous_action_id is not None:
                raise NewRolloutStartAuthorizationPersistenceContractError(
                    "P9P_ACTION_LINK_MISMATCH"
                )
        elif action.previous_action_id != previous.action_id:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTION_LINK_MISMATCH"
            )

        verb = action.operator_action.action
        if verb is NewRolloutStartAuthorizationAction.APPROVE:
            if len(approvers) >= REQUIRED_APPROVAL_COUNT:
                raise NewRolloutStartAuthorizationPersistenceContractError(
                    "P9P_APPROVE_AFTER_AUTHORIZED"
                )
            if action.operator_action.operator_name in approvers:
                raise NewRolloutStartAuthorizationPersistenceContractError(
                    "P9P_DUPLICATE_APPROVER"
                )
            approvers.append(action.operator_action.operator_name)
        else:
            terminal = True
        previous = action


def assert_readiness_action_binding_valid(
    evidence: NewRolloutStartAuthorizationEvidence,
    actions: list[NewRolloutStartAuthorizationActionEvidence],
) -> None:
    for action in actions:
        if (
            action.readiness_id != evidence.readiness_id
            or action.readiness_fingerprint != evidence.readiness_fingerprint
        ):
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_READINESS_BINDING_MISMATCH"
            )


def assert_activation_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not lineage:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_ACTIVATION_LINEAGE_EMPTY"
        )
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTIVATION_REPLAY_MISMATCH"
            ) from exc
        if transition.sequence_index != index:
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTIVATION_REPLAY_MISMATCH"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise NewRolloutStartAuthorizationPersistenceContractError(
                    "P9P_ACTIVATION_REPLAY_MISMATCH"
                )
        elif (
            transition.previous_transition_id != previous.transition_id
            or transition.from_state is not previous.to_state
        ):
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTIVATION_REPLAY_MISMATCH"
            )
        previous = transition


def assert_authorization_time_activation_valid(
    evidence: NewRolloutStartAuthorizationEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Validate the P8U RESET head that existed when P9M evaluated NSAE."""

    if not lineage:
        if is_new_rollout_start_authorization_granted(evidence):
            raise NewRolloutStartAuthorizationPersistenceContractError(
                "P9P_ACTIVATION_LINEAGE_EMPTY"
            )
        return
    assert_activation_lineage_valid(lineage)

    if not is_new_rollout_start_authorization_granted(evidence):
        return

    head = lineage[-1]
    if head.transition_id != evidence.reset_transition_id:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_RESET_HEAD_MISMATCH"
        )
    if head.action is not RankingActivationAction.RESET:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_RESET_HEAD_MISMATCH"
        )
    if head.previous_transition_id != evidence.confirm_transition_id:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_CONFIRM_PREDECESSOR_MISMATCH"
        )
    previous = next(
        (
            transition
            for transition in lineage
            if transition.transition_id == evidence.confirm_transition_id
        ),
        None,
    )
    if previous is None or previous.action is not RankingActivationAction.CONFIRM_ROLLBACK:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_CONFIRM_PREDECESSOR_MISMATCH"
        )
    if (
        head.to_state is not RankingRolloutActivationState.DISABLED
        or head.output_mode is not RankingRolloutOutputMode.NONE
        or evidence.observed_activation_state is not RankingRolloutActivationState.DISABLED
        or evidence.observed_output_mode is not RankingRolloutOutputMode.NONE
    ):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_RESET_HEAD_MISMATCH"
        )
    if head.adoption_id != evidence.adoption_id:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_ACTIVATION_BINDING_MISMATCH"
        )
    if head.source_gate_id != evidence.source_gate_id:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_ACTIVATION_BINDING_MISMATCH"
        )


def assert_snapshot_consistent(
    evidence: NewRolloutStartAuthorizationEvidence,
    actions: list[NewRolloutStartAuthorizationActionEvidence],
) -> int:
    prefix = snapshot_prefix_length(actions, evidence)
    if prefix is None:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_SNAPSHOT_PREFIX_NOT_FOUND"
        )
    state = derive_new_rollout_start_authorization_state(actions[:prefix])
    approvers = sorted(set(state.approver_names))
    if approvers != evidence.approver_ids or len(approvers) != evidence.approval_count:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_SNAPSHOT_APPROVAL_COUNT_MISMATCH"
        )
    if state.first_approved_at != evidence.first_approved_at:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_SNAPSHOT_FIRST_APPROVAL_MISMATCH"
        )
    if expected_expires_at(state.first_approved_at) != evidence.expires_at:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_SNAPSHOT_EXPIRATION_MISMATCH"
        )
    if prefix > 0 and (
        state.readiness_id != evidence.readiness_id
        or state.readiness_fingerprint != evidence.readiness_fingerprint
    ):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_READINESS_BINDING_MISMATCH"
        )
    if is_new_rollout_start_authorization_granted(evidence) and (
        state.lifecycle is not NewRolloutStartAuthorizationLifecycle.AUTHORIZED
        or evidence.approval_count < evidence.required_approvals
    ):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_GRANTED_SNAPSHOT_NOT_AUTHORIZED"
        )
    if state.lifecycle in TERMINAL_LIFECYCLES and prefix != len(actions):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_TERMINAL_ACTION_CORRUPTION"
        )
    return prefix


def assert_p9l_readiness_carry_through_valid(
    evidence: NewRolloutStartAuthorizationEvidence,
    stored_readiness: StoredNewRolloutReadiness | None,
) -> None:
    if stored_readiness is None:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_READINESS_NOT_FOUND"
        )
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
        readiness.reset_transition_id == evidence.reset_transition_id,
        readiness.confirm_transition_id == evidence.confirm_transition_id,
        readiness.adoption_id == evidence.adoption_id,
        readiness.source_gate_id == evidence.source_gate_id,
    )
    if not all(checks):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_READINESS_CARRY_THROUGH_MISMATCH"
        )


def assert_consumed_apply_consistent(
    evidence: NewRolloutStartAuthorizationEvidence,
    stored_apply: StoredArmDryRunTransitionApply,
) -> None:
    apply = stored_apply.evidence
    checks = (
        apply.authorization_id == evidence.authorization_id,
        apply.authorization_fingerprint == evidence.output_fingerprint,
        apply.readiness_id == evidence.readiness_id,
        apply.readiness_fingerprint == evidence.readiness_fingerprint,
        apply.reset_apply_id == evidence.reset_apply_id,
        apply.reset_authorization_id == evidence.reset_authorization_id,
        apply.rollback_close_id == evidence.rollback_close_id,
        apply.confirm_authorization_id == evidence.confirm_authorization_id,
        apply.confirm_candidate_id == evidence.confirm_candidate_id,
        apply.rollback_apply_id == evidence.rollback_apply_id,
        apply.request_authorization_id == evidence.request_authorization_id,
        apply.monitoring_candidate_id == evidence.monitoring_candidate_id,
        apply.summary_id == evidence.summary_id,
        apply.source_reset_transition_id == evidence.reset_transition_id,
        apply.source_confirm_transition_id == evidence.confirm_transition_id,
        apply.adoption_id == evidence.adoption_id,
        apply.source_gate_id == evidence.source_gate_id,
    )
    if not all(checks):
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_CONSUMED_APPLY_CARRY_THROUGH_MISMATCH"
        )


def assert_new_rollout_start_authorization_bindings(
    evidence: NewRolloutStartAuthorizationEvidence,
    actions: list[NewRolloutStartAuthorizationActionEvidence],
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> int:
    assert_action_chain_valid(actions)
    assert_readiness_action_binding_valid(evidence, actions)
    assert_authorization_time_activation_valid(evidence, activation_lineage)
    return assert_snapshot_consistent(evidence, actions)


def evaluate_new_rollout_start_authorization_persistence_status(
    stored: StoredNewRolloutStartAuthorization,
    *,
    now: datetime,
) -> NewRolloutStartAuthorizationPersistenceStatus:
    return evaluate_new_rollout_start_authorization_status(
        stored.evidence, stored.snapshot, now=now
    )


def assert_new_rollout_start_authorization_active(
    stored: StoredNewRolloutStartAuthorization,
    *,
    now: datetime,
) -> None:
    assert_new_rollout_start_authorization_persistable(stored.evidence)
    status = evaluate_new_rollout_start_authorization_status(
        stored.evidence, stored.snapshot, now=now
    )
    if stored.evidence_status is not status:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_LIFECYCLE_STATUS_MISMATCH"
        )
    if status is not NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_AUTHORIZATION_NOT_ACTIVE"
        )
    assert_new_rollout_start_authorization_bindings(
        stored.evidence, stored.actions, stored.activation_lineage
    )


def assert_new_rollout_start_authorization_valid_at_apply(
    stored: StoredNewRolloutStartAuthorization,
) -> None:
    if not stored.consumption.authorization_valid_at_apply:
        raise NewRolloutStartAuthorizationPersistenceContractError(
            "P9P_AUTHORIZATION_NOT_VALID_AT_APPLY"
        )
