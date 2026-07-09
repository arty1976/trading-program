"""P9G fail-closed rollback-authorization persistence contracts.

These guards verify, from stored data alone:

* the P9C ``CFAE`` evidence revalidates and reproduces its fingerprint,
* the ``CFAA`` action chain is well-formed (sequence, links, distinct approvers,
  no action after a terminal REJECT / WITHDRAW),
* every action binds the same ``CRCC`` candidate id and fingerprint as the evidence,
* the evidence really is a snapshot of that journal (some prefix replays to it),
* the P8U ``CRAT`` lineage head matches the evidence's CRAT / FSA / CRRG binding,
  and -- when the authorization was granted -- reads ``ROLLBACK_REQUESTED`` /
  ``LEGACY_ONLY``.

Nothing here applies a P8U ``CONFIRM_ROLLBACK`` transition, executes a rollback, or
replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_rollback_authorization_safe,
    assert_confirm_authorization_action_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    derive_confirm_authorization_state,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    ConfirmRollbackAuthorizationEvidence,
    ConfirmAuthorizationAction,
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationLifecycle,
    confirm_rollback_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_models import (
    ConfirmAuthorizationPersistenceStatus,
    StoredConfirmAuthorization,
    is_confirm_authorization_granted,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_confirm_authorization_review_rules import (
    evaluate_confirm_authorization_status,
)


class ConfirmAuthorizationPersistenceContractError(RuntimeError):
    """Raised when persisted P9G authorization evidence is unsafe/inconsistent."""


def assert_confirm_authorization_persistable(
    evidence: ConfirmRollbackAuthorizationEvidence,
) -> None:
    try:
        assert_confirm_rollback_authorization_safe(evidence)
        validated = ConfirmRollbackAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_AUTHORIZATION_EVIDENCE_UNSAFE"
        ) from exc
    if (
        confirm_rollback_authorization_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_AUTHORIZATION_FINGERPRINT_MISMATCH"
        )
    # P8Z is a gate. It never applies a transition and never executes a rollback.
    if (
        evidence.rollback_execution_allowed
        or evidence.transition_applied
        or evidence.rollback_executed
        or evidence.ranking_replacement_allowed
        or evidence.candidate_selection_replacement_allowed
    ):
        raise ConfirmAuthorizationPersistenceContractError("P9G_NO_EXECUTION_VIOLATION")


def assert_action_chain_valid(
    actions: list[ConfirmAuthorizationActionEvidence],
) -> None:
    """Independently re-verify the P8Z journal: links, quorum rules, terminality.

    An empty journal is legitimate -- it is exactly what a ``AUTHORIZATION_PENDING``
    evidence with zero approvals was evaluated against.
    """
    previous: ConfirmAuthorizationActionEvidence | None = None
    approvers: list[str] = []
    terminal = False
    for index, action in enumerate(actions):
        if terminal:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTION_AFTER_TERMINAL"
            )
        try:
            # The action's own safety + fingerprint are re-checked here.
            assert_confirm_authorization_action_safe(action)
        except Exception as exc:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTION_CHAIN_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTION_CHAIN_BROKEN"
            )
        if previous is None:
            if action.previous_action_id is not None:
                raise ConfirmAuthorizationPersistenceContractError(
                    "P9G_ACTION_CHAIN_BROKEN"
                )
        elif action.previous_action_id != previous.action_id:
            raise ConfirmAuthorizationPersistenceContractError("P9G_ACTION_CHAIN_BROKEN")

        verb = action.operator_action.action
        if verb is ConfirmAuthorizationAction.APPROVE:
            if len(approvers) >= REQUIRED_APPROVAL_COUNT:
                raise ConfirmAuthorizationPersistenceContractError(
                    "P9G_APPROVE_AFTER_AUTHORIZED"
                )
            if action.operator_action.operator_name in approvers:
                raise ConfirmAuthorizationPersistenceContractError(
                    "P9G_DUPLICATE_APPROVER"
                )
            approvers.append(action.operator_action.operator_name)
        else:
            terminal = True
        previous = action


def assert_candidate_binding_valid(
    evidence: ConfirmRollbackAuthorizationEvidence,
    actions: list[ConfirmAuthorizationActionEvidence],
) -> None:
    """Every CFAA action must bind the evidence's CRCC candidate exactly."""
    for action in actions:
        if (
            action.confirm_candidate_id != evidence.confirm_candidate_id
            or action.candidate_fingerprint != evidence.candidate_fingerprint
        ):
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_CANDIDATE_BINDING_MISMATCH"
            )


def assert_activation_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not lineage:
        raise ConfirmAuthorizationPersistenceContractError("P9G_ACTIVATION_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTIVATION_LINEAGE_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTIVATION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise ConfirmAuthorizationPersistenceContractError(
                    "P9G_ACTIVATION_LINEAGE_CHAIN_BROKEN"
                )
        elif (
            transition.previous_transition_id != previous.transition_id
            or transition.from_state is not previous.to_state
        ):
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_ACTIVATION_LINEAGE_CHAIN_BROKEN"
            )
        previous = transition


def assert_activation_binding_valid(
    evidence: ConfirmRollbackAuthorizationEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Re-verify the CRAT / FSA / CRRG binding against the stored P8U lineage."""
    assert_activation_lineage_valid(lineage)
    head = lineage[-1]

    if head.transition_id != evidence.source_transition_id:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_ACTIVATION_TRANSITION_BINDING_MISMATCH"
        )
    if head.adoption_id != evidence.adoption_id:
        raise ConfirmAuthorizationPersistenceContractError("P9G_ADOPTION_BINDING_MISMATCH")
    if head.source_gate_id != evidence.source_gate_id:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_SOURCE_GATE_BINDING_MISMATCH"
        )
    if head.to_state is not evidence.activation_state:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_ACTIVATION_STATE_BINDING_MISMATCH"
        )
    if head.output_mode is not evidence.activation_output_mode:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_ACTIVATION_OUTPUT_MODE_BINDING_MISMATCH"
        )

    if is_confirm_authorization_granted(evidence):
        # CONFIRM_ROLLBACK is only legal out of SHADOW_ACTIVE / DUAL_WRITE_SHADOW.
        if head.to_state is not RankingRolloutActivationState.ROLLBACK_REQUESTED:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_GRANTED_ACTIVATION_STATE_INVALID"
            )
        if head.output_mode is not RankingRolloutOutputMode.LEGACY_ONLY:
            raise ConfirmAuthorizationPersistenceContractError(
                "P9G_GRANTED_OUTPUT_MODE_INVALID"
            )


def assert_snapshot_consistent(
    evidence: ConfirmRollbackAuthorizationEvidence,
    actions: list[ConfirmAuthorizationActionEvidence],
) -> int:
    """The evidence must replay from some prefix of this journal. Returns its length."""
    prefix = snapshot_prefix_length(actions, evidence)
    if prefix is None:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_EVIDENCE_SNAPSHOT_NOT_IN_JOURNAL"
        )
    state = derive_confirm_authorization_state(actions[:prefix])
    if len(set(state.approver_names)) != evidence.approval_count:
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_SNAPSHOT_APPROVAL_COUNT_MISMATCH"
        )
    if is_confirm_authorization_granted(evidence) and (
        state.lifecycle is not ConfirmAuthorizationLifecycle.AUTHORIZED
    ):
        raise ConfirmAuthorizationPersistenceContractError(
            "P9G_GRANTED_SNAPSHOT_NOT_AUTHORIZED"
        )
    if state.lifecycle in TERMINAL_LIFECYCLES and prefix != len(actions):
        # A terminal action closes the journal; nothing may follow it.
        raise ConfirmAuthorizationPersistenceContractError("P9G_ACTION_AFTER_TERMINAL")
    return prefix


def assert_confirm_authorization_bindings(
    evidence: ConfirmRollbackAuthorizationEvidence,
    actions: list[ConfirmAuthorizationActionEvidence],
    activation_lineage: list[RankingRolloutActivationTransitionEvidence],
) -> int:
    assert_action_chain_valid(actions)
    assert_candidate_binding_valid(evidence, actions)
    assert_activation_binding_valid(evidence, activation_lineage)
    return assert_snapshot_consistent(evidence, actions)


def evaluate_confirm_authorization_persistence_status(
    stored: StoredConfirmAuthorization,
    *,
    now: datetime,
) -> ConfirmAuthorizationPersistenceStatus:
    return evaluate_confirm_authorization_status(
        stored.evidence, stored.snapshot, now=now
    )


def assert_confirm_authorization_active(
    stored: StoredConfirmAuthorization,
    *,
    now: datetime,
) -> None:
    """Downstream guard: this authorization is granted, unrevoked and unexpired."""
    assert_confirm_authorization_persistable(stored.evidence)
    status = evaluate_confirm_authorization_status(
        stored.evidence, stored.snapshot, now=now
    )
    if stored.evidence_status is not status:
        raise ConfirmAuthorizationPersistenceContractError("P9G_LIFECYCLE_STATUS_MISMATCH")
    if status is not ConfirmAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE:
        raise ConfirmAuthorizationPersistenceContractError("P9G_AUTHORIZATION_NOT_ACTIVE")
    assert_confirm_authorization_bindings(
        stored.evidence, stored.actions, stored.activation_lineage
    )
    # An active authorization still applies nothing: P9A is the only phase that
    # may run the P8U CONFIRM_ROLLBACK transition, and only via the P8U machine.
