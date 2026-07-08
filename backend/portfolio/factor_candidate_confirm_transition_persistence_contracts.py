"""P9E fail-closed confirm transition persistence contracts.

These guards keep the P9D apply evidence safe on the persistence boundary: the
source must revalidate, its output fingerprint must reproduce, and every
no-execution flag must stay pinned. They also verify both lineages -- the P8U
``CRAT`` transition chain and the P9C ``CFAA`` authorization chain -- and the whole
rollback chain's carry-through (``CFAE`` -> ``CRCC`` -> ``RTAE`` -> ``RRAE`` ->
``DMRC`` -> ``CDMS``).

``transition_applied`` may be true -- that is what P9D records. Nothing here (and
no other P9E path) executes a system rollback, applies a P8U transition, or
replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_authorization_action_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    derive_confirm_authorization_state,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationLifecycle,
)
from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    assert_confirm_transition_apply_safe,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
    confirm_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    CARRY_THROUGH_KEYS,
    ConfirmTransitionPersistenceStatus,
    StoredConfirmTransitionApply,
)
from backend.portfolio.factor_candidate_confirm_transition_review_rules import (
    ConfirmTransitionReviewPolicy,
    evaluate_confirm_transition_status,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


class ConfirmTransitionPersistenceContractError(RuntimeError):
    """Raised when persisted P9E confirm transition evidence is unsafe."""


def assert_confirm_transition_persistable(
    evidence: ConfirmTransitionApplyEvidence,
) -> None:
    try:
        assert_confirm_transition_apply_safe(evidence)
        validated = ConfirmTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise ConfirmTransitionPersistenceContractError(
            "P9E_APPLY_EVIDENCE_UNSAFE"
        ) from exc
    if confirm_transition_apply_fingerprint(validated) != validated.output_fingerprint:
        raise ConfirmTransitionPersistenceContractError("P9E_APPLY_FINGERPRINT_MISMATCH")


def assert_carry_through_complete(evidence: ConfirmTransitionApplyEvidence) -> None:
    """Every id of the rollback chain must be present and well-formed."""
    prefixes = {
        "authorization_id": "CFAE-",
        "confirm_candidate_id": "CRCC-",
        "source_apply_id": "RTAE-",
        "request_authorization_id": "RRAE-",
        "monitoring_candidate_id": "DMRC-",
        "summary_id": "CDMS-",
    }
    for key in CARRY_THROUGH_KEYS:
        value = getattr(evidence, key, None)
        if not value or not value.startswith(prefixes[key]):
            raise ConfirmTransitionPersistenceContractError(
                "P9E_CARRY_THROUGH_INCOMPLETE"
            )


def assert_transition_lineage_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Independently re-verify the P8U chain: sequence, links, state continuity."""
    if not lineage:
        raise ConfirmTransitionPersistenceContractError("P9E_TRANSITION_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_TRANSITION_LINEAGE_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_TRANSITION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if transition.previous_transition_id is not None:
                raise ConfirmTransitionPersistenceContractError(
                    "P9E_TRANSITION_LINEAGE_CHAIN_BROKEN"
                )
        else:
            if (
                transition.previous_transition_id != previous.transition_id
                or transition.from_state is not previous.to_state
            ):
                raise ConfirmTransitionPersistenceContractError(
                    "P9E_TRANSITION_LINEAGE_CHAIN_BROKEN"
                )
        previous = transition


def assert_authorization_lineage_valid(
    lineage: list[ConfirmAuthorizationActionEvidence],
    evidence: ConfirmTransitionApplyEvidence,
) -> None:
    """Re-verify the P9C CFAA chain and its binding to this confirm candidate."""
    if not lineage:
        raise ConfirmTransitionPersistenceContractError("P9E_AUTHORIZATION_LINEAGE_EMPTY")
    previous: ConfirmAuthorizationActionEvidence | None = None
    for index, action in enumerate(lineage):
        try:
            assert_confirm_authorization_action_safe(action)
        except Exception as exc:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_LINEAGE_UNSAFE"
            ) from exc
        if action.sequence_index != index:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if previous is None:
            if action.previous_action_id is not None:
                raise ConfirmTransitionPersistenceContractError(
                    "P9E_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
                )
        elif action.previous_action_id != previous.action_id:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_LINEAGE_CHAIN_BROKEN"
            )
        if (
            action.confirm_candidate_id != evidence.confirm_candidate_id
            or action.candidate_fingerprint != evidence.candidate_fingerprint
        ):
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_CANDIDATE_BINDING_MISMATCH"
            )
        previous = action

    if evidence.transition_applied:
        state = derive_confirm_authorization_state(lineage)
        if state.lifecycle is not ConfirmAuthorizationLifecycle.AUTHORIZED:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_LINEAGE_NOT_AUTHORIZED"
            )
        if sorted(set(state.approver_names)) != evidence.approver_names:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_AUTHORIZATION_APPROVER_MISMATCH"
            )


def assert_apply_binding_valid(
    evidence: ConfirmTransitionApplyEvidence,
    transition_lineage: list[RankingRolloutActivationTransitionEvidence],
    authorization_lineage: list[ConfirmAuthorizationActionEvidence],
) -> None:
    """Re-verify the CRAT / FSA / CRRG binding and both lineages."""
    assert_carry_through_complete(evidence)
    assert_transition_lineage_valid(transition_lineage)
    assert_authorization_lineage_valid(authorization_lineage, evidence)
    head = transition_lineage[-1]

    if evidence.transition_applied:
        if head.transition_id != evidence.applied_transition_id:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_APPLIED_TRANSITION_BINDING_MISMATCH"
            )
        if head.to_state is not RankingRolloutActivationState.ROLLED_BACK:
            raise ConfirmTransitionPersistenceContractError("P9E_APPLIED_STATE_MISMATCH")
        if head.output_mode is not RankingRolloutOutputMode.NONE:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_APPLIED_OUTPUT_MODE_MISMATCH"
            )
        if head.previous_transition_id != evidence.source_transition_id:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_SOURCE_TRANSITION_BINDING_MISMATCH"
            )
    else:
        if evidence.applied_transition_id is not None:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_BLOCKED_APPLY_HAS_TRANSITION"
            )
        if head.to_state is not evidence.observed_activation_state:
            raise ConfirmTransitionPersistenceContractError(
                "P9E_OBSERVED_STATE_BINDING_MISMATCH"
            )

    if head.adoption_id is not None and head.adoption_id != evidence.adoption_id:
        raise ConfirmTransitionPersistenceContractError("P9E_ADOPTION_BINDING_MISMATCH")
    if head.source_gate_id != evidence.source_gate_id:
        raise ConfirmTransitionPersistenceContractError("P9E_SOURCE_GATE_BINDING_MISMATCH")


def evaluate_confirm_transition_persistence_status(
    evidence: ConfirmTransitionApplyEvidence,
    stored: StoredConfirmTransitionApply,
    *,
    policy: ConfirmTransitionReviewPolicy | None = None,
) -> ConfirmTransitionPersistenceStatus:
    return evaluate_confirm_transition_status(evidence, stored.reviews, policy=policy)


def assert_rollback_chain_closed(
    stored: StoredConfirmTransitionApply,
    *,
    policy: ConfirmTransitionReviewPolicy | None = None,
) -> None:
    """Downstream guard: the rollback chain is closed and uncontested."""
    assert_confirm_transition_persistable(stored.evidence)
    status = evaluate_confirm_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise ConfirmTransitionPersistenceContractError("P9E_LIFECYCLE_STATUS_MISMATCH")
    if status is not ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED:
        raise ConfirmTransitionPersistenceContractError("P9E_CHAIN_NOT_CLOSED")
    assert_apply_binding_valid(
        stored.evidence, stored.transition_lineage, stored.authorization_lineage
    )
    # The chain is closed as a state-machine record. No system rollback was ever
    # executed and the production P5C candidate ranking was never replaced.
