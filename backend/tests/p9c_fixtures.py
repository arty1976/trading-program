"""P9C fixtures: a real chain ending in a P9B CONFIRM_ROLLBACK candidate.

The whole upstream chain is genuine: a real P8U journal driven to SHADOW_ACTIVE,
a P8Y candidate bound to its head, a P8Z authorization, a real P9A apply that
advances the journal to ROLLBACK_REQUESTED, and a P9B CONFIRM review that raises
the ``CRCC`` confirm candidate. P9C therefore runs against fingerprint- and
chain-consistent inputs rather than synthetic stubs.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    ConfirmAuthorizationPolicy,
    build_confirm_authorization_action,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    append_confirm_authorization_action,
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationAction,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    ConfirmRollbackReviewCandidate,
    RollbackTransitionReview,
    RollbackTransitionReviewDecision,
    rollback_transition_review_fingerprint,
)
from backend.portfolio.factor_candidate_rollback_transition_review_rules import (
    build_confirm_rollback_candidate,
)
from backend.tests.p9b_fixtures import P9B_NOW, applied_context


P9C_NOW = datetime(2026, 7, 8, 14, 0, tzinfo=P9B_NOW.tzinfo)


def make_review(
    apply_id: str,
    decision: str,
    *,
    operator_name: str = "alice",
    reason: str = "reviewed",
    now: datetime = P9B_NOW,
) -> RollbackTransitionReview:
    payload = {
        "apply_id": apply_id,
        "operator_name": operator_name,
        "decision": RollbackTransitionReviewDecision(decision).value,
        "reason": reason,
        "reviewed_at": now,
    }
    return RollbackTransitionReview(
        review_id="RTRR-" + rollback_transition_review_fingerprint(payload)[:24], **payload
    )


class ConfirmContext:
    def __init__(self, *, activation_journal: Path, authorization_journal: Path, applied, candidate):
        self.activation_journal = activation_journal
        self.authorization_journal = authorization_journal
        self.applied = applied
        self.candidate = candidate

    @property
    def head(self):
        return self.applied.transition


def confirm_candidate_context(tmp_path, *, reviewer: str = "alice") -> ConfirmContext:
    """P8U at ROLLBACK_REQUESTED plus the P9B CRCC candidate bound to its head.

    Everything upstream is deterministic, so two contexts only differ if their
    CONFIRM reviewer differs -- that changes the review id and hence the CRCC
    fingerprint. Use ``reviewer`` when a test needs two distinct candidates.
    """
    applied = applied_context(tmp_path)
    review = make_review(applied.apply_id, "CONFIRM", operator_name=reviewer)
    candidate = build_confirm_rollback_candidate(
        applied.evidence, review, now=P9B_NOW, reviews=[]
    )
    assert candidate is not None
    return ConfirmContext(
        activation_journal=applied.ctx.activation_journal,
        authorization_journal=tmp_path / "confirm-authorization.jsonl",
        applied=applied,
        candidate=candidate,
    )


def activation_state(ctx: ConfirmContext) -> RankingActivationJournalState:
    return replay_ranking_activation_journal(ctx.activation_journal)


def matching_activation_state(candidate: ConfirmRollbackReviewCandidate):
    """The P8U journal state the candidate was bound to (ROLLBACK_REQUESTED)."""
    return RankingActivationJournalState(
        current_state=RankingRolloutActivationState.ROLLBACK_REQUESTED,
        output_mode=RankingRolloutOutputMode.LEGACY_ONLY,
        transition_count=3,
        last_transition_id=candidate.source_transition_id,
        source_gate_id=candidate.source_gate_id,
        adoption_id=candidate.adoption_id,
    )


def stale_transition_activation_state(candidate: ConfirmRollbackReviewCandidate):
    return matching_activation_state(candidate).model_copy(
        update={"last_transition_id": "CRAT-" + "0" * 24}
    )


def stale_adoption_activation_state(candidate: ConfirmRollbackReviewCandidate):
    return matching_activation_state(candidate).model_copy(
        update={"adoption_id": "FSA-" + "0" * 24}
    )


def stale_gate_activation_state(candidate: ConfirmRollbackReviewCandidate):
    return matching_activation_state(candidate).model_copy(
        update={"source_gate_id": "CRRG-" + "0" * 24}
    )


def shadow_active_activation_state(candidate: ConfirmRollbackReviewCandidate):
    """Journal never left SHADOW_ACTIVE: CONFIRM_ROLLBACK is not legal there."""
    return matching_activation_state(candidate).model_copy(
        update={
            "current_state": RankingRolloutActivationState.SHADOW_ACTIVE,
            "output_mode": RankingRolloutOutputMode.DUAL_WRITE_SHADOW,
        }
    )


def rolled_back_activation_state(candidate: ConfirmRollbackReviewCandidate):
    """Journal already confirmed the rollback: nothing left to authorize."""
    return matching_activation_state(candidate).model_copy(
        update={
            "current_state": RankingRolloutActivationState.ROLLED_BACK,
            "output_mode": RankingRolloutOutputMode.NONE,
        }
    )


def record_action(
    journal_path: Path,
    candidate: ConfirmRollbackReviewCandidate,
    action: ConfirmAuthorizationAction | str,
    *,
    operator_name: str,
    reason: str = "reviewed",
    now: datetime = P9C_NOW,
    policy: ConfirmAuthorizationPolicy | None = None,
):
    state = replay_confirm_authorization_journal(journal_path)
    evidence = build_confirm_authorization_action(
        candidate,
        ConfirmAuthorizationAction(action),
        now=now,
        operator_name=operator_name,
        reason=reason,
        journal_state=state,
        policy=policy,
    )
    append_confirm_authorization_action(journal_path, evidence)
    return evidence


def authorize(
    journal_path: Path,
    candidate: ConfirmRollbackReviewCandidate,
    *,
    now: datetime = P9C_NOW,
    policy: ConfirmAuthorizationPolicy | None = None,
):
    """Two distinct operators approve, reaching the AUTHORIZED lifecycle."""
    record_action(journal_path, candidate, "APPROVE", operator_name="alice", now=now, policy=policy)
    record_action(
        journal_path,
        candidate,
        "APPROVE",
        operator_name="bob",
        now=now + timedelta(hours=1),
        policy=policy,
    )
    return replay_confirm_authorization_journal(journal_path)


__all__ = [
    "P9C_NOW",
    "make_review",
    "ConfirmContext",
    "confirm_candidate_context",
    "activation_state",
    "matching_activation_state",
    "stale_transition_activation_state",
    "stale_adoption_activation_state",
    "stale_gate_activation_state",
    "shadow_active_activation_state",
    "rolled_back_activation_state",
    "record_action",
    "authorize",
]
