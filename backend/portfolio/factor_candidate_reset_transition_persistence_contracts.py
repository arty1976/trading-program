"""P9J fail-closed RESET transition persistence contracts.

The persistence boundary revalidates P9I ``RSTE`` evidence, the P8U ``CRAT``
transition lineage, the P9H ``RSAA`` authorization lineage, and the P9E close
status that P9I carried through. P9J never applies a transition or executes a
rollback; it only stores and audits evidence.
"""

from __future__ import annotations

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
    reset_source_from_stored,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    derive_reset_authorization_state,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationActionEvidence,
    ResetAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_reset_transition_contracts import (
    assert_reset_transition_apply_safe,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
    reset_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    RESET_CARRY_THROUGH_KEYS,
    ResetTransitionPersistenceStatus,
    StoredResetTransitionApply,
)
from backend.portfolio.factor_candidate_reset_transition_review_rules import (
    ResetTransitionReviewPolicy,
    evaluate_reset_transition_status,
)


class ResetTransitionPersistenceContractError(RuntimeError):
    """Raised when persisted P9J reset transition evidence is unsafe."""


def assert_reset_transition_persistable(
    evidence: ResetTransitionApplyEvidence,
) -> None:
    try:
        assert_reset_transition_apply_safe(evidence)
        validated = ResetTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ResetTransitionPersistenceContractError(
            "P9J_APPLY_EVIDENCE_UNSAFE"
        ) from exc
    if reset_transition_apply_fingerprint(validated) != validated.output_fingerprint:
        raise ResetTransitionPersistenceContractError("P9J_APPLY_FINGERPRINT_MISMATCH")


def assert_reset_carry_through_complete(evidence: ResetTransitionApplyEvidence) -> None:
    prefixes = {
        "authorization_id": "RSAE-",
        "close_apply_id": "CTAE-",
        "confirm_authorization_id": "CFAE-",
        "confirm_candidate_id": "CRCC-",
        "rollback_apply_id": "RTAE-",
        "request_authorization_id": "RRAE-",
        "monitoring_candidate_id": "DMRC-",
        "summary_id": "CDMS-",
        "source_activation_transition_id": "CRAT-",
        "current_activation_transition_id": "CRAT-",
        "adoption_id": "FSA-",
    }
    for key in RESET_CARRY_THROUGH_KEYS:
        value = getattr(evidence, key, None)
        if not value or not value.startswith(prefixes[key]):
            raise ResetTransitionPersistenceContractError(
                "P9J_CARRY_THROUGH_INCOMPLETE"
            )
    if evidence.source_gate_id is not None and not evidence.source_gate_id.startswith(
        "CRRG-"
    ):
        raise ResetTransitionPersistenceContractError("P9J_CARRY_THROUGH_INCOMPLETE")


def assert_p9e_close_carry_through_valid(
    evidence: ResetTransitionApplyEvidence,
    stored_close: StoredConfirmTransitionApply,
) -> None:
    """Re-accept P9E only when it is still ROLLBACK_CHAIN_CLOSED and bound."""
    if (
        stored_close.evidence_status
        is not ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
    ):
        raise ResetTransitionPersistenceContractError("P9J_CLOSE_NOT_CLOSED")
    try:
        close = reset_source_from_stored(stored_close)
    except Exception as exc:
        raise ResetTransitionPersistenceContractError("P9J_CLOSE_EVIDENCE_UNSAFE") from exc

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
        raise ResetTransitionPersistenceContractError("P9J_CLOSE_CARRY_THROUGH_MISMATCH")


def assert_transition_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    if not lineage:
        raise ResetTransitionPersistenceContractError("P9J_TRANSITION_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise ResetTransitionPersistenceContractError(
                "P9J_TRANSITION_LINEAGE_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise ResetTransitionPersistenceContractError(
                "P9J_TRANSITION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise ResetTransitionPersistenceContractError(
                    "P9J_TRANSITION_LINEAGE_CHAIN_BROKEN"
                )
        else:
            if (
                transition.previous_transition_id != previous.transition_id
                or transition.from_state is not previous.to_state
            ):
                raise ResetTransitionPersistenceContractError(
                    "P9J_TRANSITION_LINEAGE_CHAIN_BROKEN"
                )
        previous = transition


def assert_authorization_lineage_valid(
    lineage: list[ResetAuthorizationActionEvidence],
    evidence: ResetTransitionApplyEvidence,
) -> None:
    if not lineage:
        raise ResetTransitionPersistenceContractError("P9J_AUTHORIZATION_LINEAGE_EMPTY")
    previous: ResetAuthorizationActionEvidence | None = None
    for index, action in enumerate(lineage):
        try:
            assert_reset_authorization_action_safe(action)
        except Exception as exc:
            raise ResetTransitionPersistenceContractError(
                "P9J_AUTHORIZATION_LINEAGE_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise ResetTransitionPersistenceContractError(
                "P9J_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if action.previous_action_id is not None:
                raise ResetTransitionPersistenceContractError(
                    "P9J_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
                )
        elif action.previous_action_id != previous.action_id:
            raise ResetTransitionPersistenceContractError(
                "P9J_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if (
            action.close_apply_id != evidence.close_apply_id
            or action.close_fingerprint != evidence.close_fingerprint
        ):
            raise ResetTransitionPersistenceContractError(
                "P9J_AUTHORIZATION_CLOSE_BINDING_MISMATCH"
            )
        previous = action

    state = derive_reset_authorization_state(lineage)
    lineage_authorized = (
        state.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED
        and state.close_apply_id == evidence.close_apply_id
        and state.close_fingerprint == evidence.close_fingerprint
        and sorted(set(state.approver_names)) == evidence.approver_names
    )
    if lineage_authorized != evidence.authorization_still_authorized:
        raise ResetTransitionPersistenceContractError(
            "P9J_AUTHORIZATION_REPLAY_STATUS_MISMATCH"
        )
    if evidence.transition_applied and not lineage_authorized:
        raise ResetTransitionPersistenceContractError(
            "P9J_AUTHORIZATION_LINEAGE_NOT_AUTHORIZED"
        )


def assert_apply_binding_valid(
    evidence: ResetTransitionApplyEvidence,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[ResetAuthorizationActionEvidence],
) -> None:
    assert_reset_carry_through_complete(evidence)
    assert_transition_lineage_valid(transition_lineage)
    assert_authorization_lineage_valid(authorization_lineage, evidence)
    head = transition_lineage[-1]

    if evidence.transition_applied:
        if head.transition_id != evidence.applied_transition_id:
            raise ResetTransitionPersistenceContractError(
                "P9J_APPLIED_TRANSITION_BINDING_MISMATCH"
            )
        if head.action is not RankingActivationAction.RESET:
            raise ResetTransitionPersistenceContractError("P9J_APPLIED_ACTION_MISMATCH")
        if head.from_state is not RankingRolloutActivationState.ROLLED_BACK:
            raise ResetTransitionPersistenceContractError(
                "P9J_APPLIED_FROM_STATE_MISMATCH"
            )
        if head.to_state is not RankingRolloutActivationState.DISABLED:
            raise ResetTransitionPersistenceContractError("P9J_APPLIED_STATE_MISMATCH")
        if head.output_mode is not RankingRolloutOutputMode.NONE:
            raise ResetTransitionPersistenceContractError(
                "P9J_APPLIED_OUTPUT_MODE_MISMATCH"
            )
        if head.previous_transition_id != evidence.current_activation_transition_id:
            raise ResetTransitionPersistenceContractError(
                "P9J_CURRENT_TRANSITION_BINDING_MISMATCH"
            )
        if (
            evidence.resulting_activation_state
            is not RankingRolloutActivationState.DISABLED
            or evidence.resulting_output_mode is not RankingRolloutOutputMode.NONE
        ):
            raise ResetTransitionPersistenceContractError(
                "P9J_RESULTING_STATE_MISMATCH"
            )
    else:
        if evidence.applied_transition_id is not None:
            raise ResetTransitionPersistenceContractError(
                "P9J_BLOCKED_APPLY_HAS_TRANSITION"
            )
        if head.to_state is not evidence.observed_activation_state:
            raise ResetTransitionPersistenceContractError(
                "P9J_OBSERVED_STATE_BINDING_MISMATCH"
            )
        if head.output_mode is not evidence.observed_output_mode:
            raise ResetTransitionPersistenceContractError(
                "P9J_OBSERVED_OUTPUT_MODE_BINDING_MISMATCH"
            )

    confirm_head = transition_lineage[-2] if evidence.transition_applied else head
    if evidence.head_is_confirm_rollback:
        if confirm_head.transition_id != evidence.current_activation_transition_id:
            raise ResetTransitionPersistenceContractError(
                "P9J_CONFIRM_HEAD_BINDING_MISMATCH"
            )
        if confirm_head.action is not RankingActivationAction.CONFIRM_ROLLBACK:
            raise ResetTransitionPersistenceContractError(
                "P9J_CONFIRM_HEAD_ACTION_MISMATCH"
            )
        if confirm_head.previous_transition_id != evidence.source_activation_transition_id:
            raise ResetTransitionPersistenceContractError(
                "P9J_CONFIRM_HEAD_SOURCE_MISMATCH"
            )
        if (
            confirm_head.to_state is not RankingRolloutActivationState.ROLLED_BACK
            or confirm_head.output_mode is not RankingRolloutOutputMode.NONE
        ):
            raise ResetTransitionPersistenceContractError(
                "P9J_CONFIRM_HEAD_STATE_MISMATCH"
            )
    if evidence.source_state_ok and (
        evidence.observed_activation_state is not RankingRolloutActivationState.ROLLED_BACK
        or evidence.observed_output_mode is not RankingRolloutOutputMode.NONE
    ):
        raise ResetTransitionPersistenceContractError("P9J_SOURCE_STATE_MISMATCH")

    if head.adoption_id is not None and head.adoption_id != evidence.adoption_id:
        raise ResetTransitionPersistenceContractError("P9J_ADOPTION_BINDING_MISMATCH")
    if head.source_gate_id != evidence.source_gate_id:
        raise ResetTransitionPersistenceContractError("P9J_SOURCE_GATE_BINDING_MISMATCH")


def evaluate_reset_transition_persistence_status(
    evidence: ResetTransitionApplyEvidence,
    stored: StoredResetTransitionApply,
    *,
    policy: ResetTransitionReviewPolicy | None = None,
) -> ResetTransitionPersistenceStatus:
    return evaluate_reset_transition_status(evidence, stored.reviews, policy=policy)


def assert_reset_cycle_closed(
    stored: StoredResetTransitionApply,
    *,
    policy: ResetTransitionReviewPolicy | None = None,
) -> None:
    assert_reset_transition_persistable(stored.evidence)
    status = evaluate_reset_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise ResetTransitionPersistenceContractError("P9J_LIFECYCLE_STATUS_MISMATCH")
    if status is not ResetTransitionPersistenceStatus.RESET_CYCLE_CLOSED:
        raise ResetTransitionPersistenceContractError("P9J_RESET_CYCLE_NOT_CLOSED")
    assert_apply_binding_valid(
        stored.evidence, stored.transition_lineage, stored.authorization_lineage
    )
