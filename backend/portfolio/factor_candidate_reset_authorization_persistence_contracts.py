"""P9K fail-closed RESET authorization persistence contracts.

These guards verify, from stored data alone:

* P9H ``RSAE`` evidence revalidates and reproduces its fingerprint,
* the ``RSAA`` action chain is well-formed and bound to the same P9E close row,
* the evidence is a snapshot of that journal via ``snapshot_prefix_length``,
* the P8U lineage head is the P9D CONFIRM_ROLLBACK ``CRAT`` at ROLLED_BACK / NONE,
* the P9E close row still carries the same closed rollback chain, and
* any already-persisted P9J RESET row for the same authorization agrees.

P9K never applies RESET, executes a rollback, replaces ranking output, submits an
order, or touches OMS / broker / KIS paths.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
    StoredConfirmTransitionApply,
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
from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    assert_reset_authorization_action_safe,
    assert_reset_authorization_safe,
    reset_source_from_stored,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    derive_reset_authorization_state,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    RESET_FALSE_FLAG_KEYS,
    TERMINAL_LIFECYCLES,
    ResetAuthorizationAction,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationLifecycle,
    reset_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    ResetAuthorizationPersistenceStatus,
    StoredResetAuthorization,
    is_reset_authorization_granted,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_reset_authorization_review_rules import (
    evaluate_reset_authorization_status,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    StoredResetTransitionApply,
)


class ResetAuthorizationPersistenceContractError(RuntimeError):
    """Raised when persisted P9K authorization evidence is unsafe/inconsistent."""


def assert_reset_authorization_persistable(
    evidence: ResetAuthorizationEvidence,
) -> None:
    try:
        assert_reset_authorization_safe(evidence)
        validated = ResetAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_AUTHORIZATION_EVIDENCE_UNSAFE"
        ) from exc
    if reset_authorization_fingerprint(validated) != validated.output_fingerprint:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_AUTHORIZATION_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(getattr(evidence, key) for key in RESET_FALSE_FLAG_KEYS):
        raise ResetAuthorizationPersistenceContractError("P9K_NO_EXECUTION_VIOLATION")


def assert_action_chain_valid(
    actions: list[ResetAuthorizationActionEvidence],
) -> None:
    previous: ResetAuthorizationActionEvidence | None = None
    approvers: list[str] = []
    terminal = False
    for index, action in enumerate(actions):
        if terminal:
            raise ResetAuthorizationPersistenceContractError("P9K_ACTION_AFTER_TERMINAL")
        try:
            assert_reset_authorization_action_safe(action)
        except Exception as exc:
            raise ResetAuthorizationPersistenceContractError(
                "P9K_ACTION_CHAIN_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise ResetAuthorizationPersistenceContractError("P9K_ACTION_CHAIN_BROKEN")
        if previous is None:
            if action.previous_action_id is not None:
                raise ResetAuthorizationPersistenceContractError(
                    "P9K_ACTION_CHAIN_BROKEN"
                )
        elif action.previous_action_id != previous.action_id:
            raise ResetAuthorizationPersistenceContractError("P9K_ACTION_CHAIN_BROKEN")

        verb = action.operator_action.action
        if verb is ResetAuthorizationAction.APPROVE:
            if len(approvers) >= REQUIRED_APPROVAL_COUNT:
                raise ResetAuthorizationPersistenceContractError(
                    "P9K_APPROVE_AFTER_AUTHORIZED"
                )
            if action.operator_action.operator_name in approvers:
                raise ResetAuthorizationPersistenceContractError("P9K_DUPLICATE_APPROVER")
            approvers.append(action.operator_action.operator_name)
        else:
            terminal = True
        previous = action


def assert_close_action_binding_valid(
    evidence: ResetAuthorizationEvidence,
    actions: list[ResetAuthorizationActionEvidence],
) -> None:
    for action in actions:
        if (
            action.close_apply_id != evidence.close_apply_id
            or action.close_fingerprint != evidence.close_fingerprint
        ):
            raise ResetAuthorizationPersistenceContractError(
                "P9K_ACTION_CLOSE_BINDING_MISMATCH"
            )


def assert_activation_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not lineage:
        raise ResetAuthorizationPersistenceContractError("P9K_ACTIVATION_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise ResetAuthorizationPersistenceContractError(
                "P9K_ACTIVATION_LINEAGE_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise ResetAuthorizationPersistenceContractError(
                "P9K_ACTIVATION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise ResetAuthorizationPersistenceContractError(
                    "P9K_ACTIVATION_LINEAGE_CHAIN_BROKEN"
                )
        elif (
            transition.previous_transition_id != previous.transition_id
            or transition.from_state is not previous.to_state
        ):
            raise ResetAuthorizationPersistenceContractError(
                "P9K_ACTIVATION_LINEAGE_CHAIN_BROKEN"
            )
        previous = transition


def assert_activation_binding_valid(
    evidence: ResetAuthorizationEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Re-verify the P8U head as the P9D CONFIRM_ROLLBACK CRAT."""

    assert_activation_lineage_valid(lineage)
    head = lineage[-1]
    if head.transition_id != evidence.current_activation_transition_id:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_CURRENT_TRANSITION_BINDING_MISMATCH"
        )
    if head.previous_transition_id != evidence.source_activation_transition_id:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_SOURCE_TRANSITION_BINDING_MISMATCH"
        )
    if head.action is not RankingActivationAction.CONFIRM_ROLLBACK:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_CONFIRM_HEAD_ACTION_MISMATCH"
        )
    if head.adoption_id != evidence.adoption_id:
        raise ResetAuthorizationPersistenceContractError("P9K_ADOPTION_BINDING_MISMATCH")
    if head.source_gate_id != evidence.source_gate_id:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_SOURCE_GATE_BINDING_MISMATCH"
        )
    if head.to_state is not evidence.observed_activation_state:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_ACTIVATION_STATE_BINDING_MISMATCH"
        )
    if head.output_mode is not evidence.observed_output_mode:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_ACTIVATION_OUTPUT_MODE_BINDING_MISMATCH"
        )

    if (
        head.to_state is not RankingRolloutActivationState.ROLLED_BACK
        or head.output_mode is not RankingRolloutOutputMode.NONE
    ):
        raise ResetAuthorizationPersistenceContractError("P9K_RESET_SOURCE_STATE_INVALID")


def assert_snapshot_consistent(
    evidence: ResetAuthorizationEvidence,
    actions: list[ResetAuthorizationActionEvidence],
) -> int:
    prefix = snapshot_prefix_length(actions, evidence)
    if prefix is None:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_EVIDENCE_SNAPSHOT_NOT_IN_JOURNAL"
        )
    state = derive_reset_authorization_state(actions[:prefix])
    if len(set(state.approver_names)) != evidence.approval_count:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_SNAPSHOT_APPROVAL_COUNT_MISMATCH"
        )
    if state.first_approved_at != evidence.first_approved_at:
        raise ResetAuthorizationPersistenceContractError(
            "P9K_SNAPSHOT_FIRST_APPROVAL_MISMATCH"
        )
    if is_reset_authorization_granted(evidence) and (
        state.lifecycle is not ResetAuthorizationLifecycle.AUTHORIZED
    ):
        raise ResetAuthorizationPersistenceContractError(
            "P9K_GRANTED_SNAPSHOT_NOT_AUTHORIZED"
        )
    if state.lifecycle in TERMINAL_LIFECYCLES and prefix != len(actions):
        raise ResetAuthorizationPersistenceContractError("P9K_ACTION_AFTER_TERMINAL")
    return prefix


def assert_p9e_close_carry_through_valid(
    evidence: ResetAuthorizationEvidence,
    stored_close: StoredConfirmTransitionApply,
) -> None:
    if (
        stored_close.evidence_status
        is not ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
    ):
        raise ResetAuthorizationPersistenceContractError("P9K_CLOSE_NOT_CLOSED")
    try:
        close = reset_source_from_stored(stored_close)
    except Exception as exc:
        raise ResetAuthorizationPersistenceContractError("P9K_CLOSE_EVIDENCE_UNSAFE") from exc

    checks = (
        close.apply_id == evidence.close_apply_id,
        close.output_fingerprint == evidence.close_fingerprint,
        close.authorization_id == evidence.confirm_authorization_id,
        close.confirm_candidate_id == evidence.confirm_candidate_id,
        close.source_apply_id == evidence.rollback_apply_id,
        close.request_authorization_id == evidence.request_authorization_id,
        close.monitoring_candidate_id == evidence.monitoring_candidate_id,
        close.summary_id == evidence.summary_id,
        close.source_transition_id == evidence.source_activation_transition_id,
        close.applied_transition_id == evidence.current_activation_transition_id,
        close.adoption_id == evidence.adoption_id,
        close.source_gate_id == evidence.source_gate_id,
        close.transition_applied is True,
        close.resulting_activation_state is RankingRolloutActivationState.ROLLED_BACK,
        close.resulting_output_mode is RankingRolloutOutputMode.NONE,
    )
    if not all(checks):
        raise ResetAuthorizationPersistenceContractError(
            "P9K_CLOSE_CARRY_THROUGH_MISMATCH"
        )


def assert_p9j_reset_rows_consistent(
    evidence: ResetAuthorizationEvidence,
    stored_resets: list[StoredResetTransitionApply],
) -> None:
    """If downstream P9J rows already exist, they must point to this same RSAE."""

    for stored in stored_resets:
        reset = stored.evidence
        checks = (
            reset.authorization_id == evidence.authorization_id,
            reset.authorization_fingerprint == evidence.output_fingerprint,
            reset.close_apply_id == evidence.close_apply_id,
            reset.close_fingerprint == evidence.close_fingerprint,
            reset.confirm_authorization_id == evidence.confirm_authorization_id,
            reset.confirm_candidate_id == evidence.confirm_candidate_id,
            reset.rollback_apply_id == evidence.rollback_apply_id,
            reset.request_authorization_id == evidence.request_authorization_id,
            reset.monitoring_candidate_id == evidence.monitoring_candidate_id,
            reset.summary_id == evidence.summary_id,
            reset.source_activation_transition_id
            == evidence.source_activation_transition_id,
            reset.current_activation_transition_id
            == evidence.current_activation_transition_id,
            reset.adoption_id == evidence.adoption_id,
            reset.source_gate_id == evidence.source_gate_id,
        )
        if not all(checks):
            raise ResetAuthorizationPersistenceContractError(
                "P9K_RESET_ROW_CARRY_THROUGH_MISMATCH"
            )


def assert_reset_authorization_bindings(
    evidence: ResetAuthorizationEvidence,
    actions: list[ResetAuthorizationActionEvidence],
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> int:
    assert_action_chain_valid(actions)
    assert_close_action_binding_valid(evidence, actions)
    assert_activation_binding_valid(evidence, activation_lineage)
    return assert_snapshot_consistent(evidence, actions)


def evaluate_reset_authorization_persistence_status(
    stored: StoredResetAuthorization,
    *,
    now: datetime,
) -> ResetAuthorizationPersistenceStatus:
    return evaluate_reset_authorization_status(stored.evidence, stored.snapshot, now=now)


def assert_reset_authorization_active(
    stored: StoredResetAuthorization,
    *,
    now: datetime,
) -> None:
    assert_reset_authorization_persistable(stored.evidence)
    status = evaluate_reset_authorization_status(stored.evidence, stored.snapshot, now=now)
    if stored.evidence_status is not status:
        raise ResetAuthorizationPersistenceContractError("P9K_LIFECYCLE_STATUS_MISMATCH")
    if status is not ResetAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE:
        raise ResetAuthorizationPersistenceContractError("P9K_AUTHORIZATION_NOT_ACTIVE")
    assert_reset_authorization_bindings(
        stored.evidence, stored.actions, stored.activation_lineage
    )
