"""P9B fail-closed rollback transition persistence contracts.

These guards keep the P9A apply evidence safe on the persistence boundary: the
source must revalidate, its output fingerprint must reproduce, and every
no-execution flag must stay pinned. They also verify the RRAE / DMRC / CRAT
binding and the P8U lineage chain the evidence claims.

``transition_applied`` may be true -- that is what P9A records. Nothing here (and
no other P9B path) executes a system rollback, applies a further P8U transition,
or replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_transition_safe,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    assert_rollback_transition_apply_safe,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
    rollback_transition_apply_fingerprint,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    ConfirmRollbackReviewCandidate,
    RollbackTransitionPersistenceStatus,
    RollbackTransitionPreflightEvidence,
    StoredRollbackTransitionApply,
    confirm_rollback_candidate_fingerprint,
    rollback_transition_preflight_fingerprint,
)
from backend.portfolio.factor_candidate_rollback_transition_review_rules import (
    RollbackTransitionReviewPolicy,
    evaluate_rollback_transition_status,
)


class RollbackTransitionPersistenceContractError(RuntimeError):
    """Raised when persisted P9B rollback transition evidence is unsafe."""


def assert_rollback_transition_persistable(
    evidence: RollbackTransitionApplyEvidence,
) -> None:
    try:
        assert_rollback_transition_apply_safe(evidence)
        validated = RollbackTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise RollbackTransitionPersistenceContractError(
            "P9B_APPLY_EVIDENCE_UNSAFE"
        ) from exc
    if rollback_transition_apply_fingerprint(validated) != validated.output_fingerprint:
        raise RollbackTransitionPersistenceContractError(
            "P9B_APPLY_FINGERPRINT_MISMATCH"
        )


def assert_preflight_persistable(evidence: RollbackTransitionPreflightEvidence) -> None:
    try:
        validated = RollbackTransitionPreflightEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise RollbackTransitionPersistenceContractError(
            "P9B_PREFLIGHT_EVIDENCE_UNSAFE"
        ) from exc
    if (
        rollback_transition_preflight_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise RollbackTransitionPersistenceContractError(
            "P9B_PREFLIGHT_FINGERPRINT_MISMATCH"
        )
    if validated.transition_applied or validated.rollback_executed:
        raise RollbackTransitionPersistenceContractError("P9B_PREFLIGHT_APPLIED_FLAG")


def assert_confirm_candidate_safe(candidate: ConfirmRollbackReviewCandidate) -> None:
    try:
        validated = ConfirmRollbackReviewCandidate.model_validate(
            candidate.model_dump(mode="python")
        )
    except Exception as exc:
        raise RollbackTransitionPersistenceContractError(
            "P9B_CONFIRM_CANDIDATE_UNSAFE"
        ) from exc
    if (
        confirm_rollback_candidate_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise RollbackTransitionPersistenceContractError(
            "P9B_CONFIRM_CANDIDATE_FINGERPRINT_MISMATCH"
        )
    if (
        candidate.rollback_execution_allowed
        or candidate.ranking_replacement_allowed
        or candidate.candidate_selection_replacement_allowed
        or candidate.transition_applied
        or candidate.executed
    ):
        raise RollbackTransitionPersistenceContractError(
            "P9B_CONFIRM_EXECUTION_FORBIDDEN"
        )


def assert_lineage_chain_valid(
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Independently re-verify the P8U chain: sequence, links, state continuity."""
    if not lineage:
        raise RollbackTransitionPersistenceContractError("P9B_LINEAGE_EMPTY")
    previous: RankingRolloutActivationTransitionEvidence | None = None
    for index, transition in enumerate(lineage):
        try:
            assert_ranking_activation_transition_safe(transition)
        except Exception as exc:
            raise RollbackTransitionPersistenceContractError(
                "P9B_LINEAGE_TRANSITION_UNSAFE"
            ) from exc
        if transition.sequence_index != index:
            raise RollbackTransitionPersistenceContractError("P9B_LINEAGE_CHAIN_BROKEN")
        if previous is None:
            if transition.previous_transition_id is not None:
                raise RollbackTransitionPersistenceContractError(
                    "P9B_LINEAGE_CHAIN_BROKEN"
                )
        else:
            if (
                transition.previous_transition_id != previous.transition_id
                or transition.from_state is not previous.to_state
            ):
                raise RollbackTransitionPersistenceContractError(
                    "P9B_LINEAGE_CHAIN_BROKEN"
                )
        previous = transition


def assert_apply_binding_valid(
    evidence: RollbackTransitionApplyEvidence,
    lineage: list[RankingRolloutActivationTransitionEvidence],
) -> None:
    """Re-verify the RRAE / DMRC / CRAT binding against the stored lineage."""
    assert_lineage_chain_valid(lineage)
    head = lineage[-1]

    if evidence.transition_applied:
        if head.transition_id != evidence.applied_transition_id:
            raise RollbackTransitionPersistenceContractError(
                "P9B_APPLIED_TRANSITION_BINDING_MISMATCH"
            )
        if head.to_state is not RankingRolloutActivationState.ROLLBACK_REQUESTED:
            raise RollbackTransitionPersistenceContractError(
                "P9B_APPLIED_STATE_MISMATCH"
            )
        if head.output_mode is not RankingRolloutOutputMode.LEGACY_ONLY:
            raise RollbackTransitionPersistenceContractError(
                "P9B_APPLIED_OUTPUT_MODE_MISMATCH"
            )
        if head.previous_transition_id != evidence.source_transition_id:
            raise RollbackTransitionPersistenceContractError(
                "P9B_SOURCE_TRANSITION_BINDING_MISMATCH"
            )
    else:
        if evidence.applied_transition_id is not None:
            raise RollbackTransitionPersistenceContractError(
                "P9B_BLOCKED_APPLY_HAS_TRANSITION"
            )
        if head.to_state is not evidence.observed_activation_state:
            raise RollbackTransitionPersistenceContractError(
                "P9B_OBSERVED_STATE_BINDING_MISMATCH"
            )

    if head.adoption_id is not None and head.adoption_id != evidence.adoption_id:
        # The applied transition inherits the adoption lineage of its parent.
        raise RollbackTransitionPersistenceContractError("P9B_ADOPTION_BINDING_MISMATCH")
    if head.source_gate_id != evidence.source_gate_id:
        raise RollbackTransitionPersistenceContractError(
            "P9B_SOURCE_GATE_BINDING_MISMATCH"
        )


def evaluate_rollback_transition_persistence_status(
    evidence: RollbackTransitionApplyEvidence,
    stored: StoredRollbackTransitionApply,
    *,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> RollbackTransitionPersistenceStatus:
    return evaluate_rollback_transition_status(evidence, stored.reviews, policy=policy)


def assert_confirm_rollback_candidate(
    stored: StoredRollbackTransitionApply,
    *,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> None:
    assert_rollback_transition_persistable(stored.evidence)
    status = evaluate_rollback_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise RollbackTransitionPersistenceContractError("P9B_LIFECYCLE_STATUS_MISMATCH")
    if status is not RollbackTransitionPersistenceStatus.CONFIRM_ROLLBACK_CANDIDATE:
        raise RollbackTransitionPersistenceContractError("P9B_CONFIRM_NOT_READY")
    if not stored.confirm_candidates:
        raise RollbackTransitionPersistenceContractError("P9B_CONFIRM_CANDIDATE_MISSING")
    for candidate in stored.confirm_candidates:
        assert_confirm_candidate_safe(candidate)
    # A confirm review candidate only proposes that an operator run the P8U
    # CONFIRM_ROLLBACK action. No P9B path applies it or executes a rollback.
