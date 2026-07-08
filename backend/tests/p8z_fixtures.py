"""P8Z fixtures: a real P8Y rollback review candidate plus journal helpers.

``rollback_candidate`` builds a genuine P8Y ``RankingRollbackReviewCandidate`` by
escalating a breach monitoring summary, so the P8Z gate is exercised against a
fingerprint-consistent candidate. ``matching_activation_state`` returns the P8U
journal state that candidate was bound to; the ``stale_*`` variants break exactly
one binding so the gate's re-verification can be tested.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    RankingRollbackReviewCandidate,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    build_rollback_review_candidate,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    RollbackAuthorizationPolicy,
    build_rollback_authorization_action,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    append_rollback_authorization_action,
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RollbackAuthorizationAction,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    attention_summary,
    breach_summary,
    make_review,
)


KST = ZoneInfo("Asia/Seoul")
P8Z_NOW = datetime(2026, 7, 8, 11, 0, tzinfo=KST)


def rollback_candidate(seed: str = "breach") -> RankingRollbackReviewCandidate:
    summary = breach_summary(seed)
    review = make_review(summary.summary_id, "ESCALATE", now=P8Y_NOW)
    candidate = build_rollback_review_candidate(summary, review, now=P8Y_NOW)
    assert candidate is not None
    return candidate


def attention_candidate(seed: str = "attention") -> RankingRollbackReviewCandidate:
    summary = attention_summary(seed)
    review = make_review(summary.summary_id, "ESCALATE", now=P8Y_NOW)
    candidate = build_rollback_review_candidate(summary, review, now=P8Y_NOW)
    assert candidate is not None
    return candidate


def matching_activation_state(
    candidate: RankingRollbackReviewCandidate,
) -> RankingActivationJournalState:
    """The P8U journal state the candidate was bound to at escalation time."""
    return RankingActivationJournalState(
        current_state=RankingRolloutActivationState.SHADOW_ACTIVE,
        output_mode=RankingRolloutOutputMode.DUAL_WRITE_SHADOW,
        transition_count=3,
        last_transition_id=candidate.activation_transition_id,
        source_gate_id=candidate.source_gate_id,
        adoption_id=candidate.adoption_id,
    )


def stale_transition_activation_state(
    candidate: RankingRollbackReviewCandidate,
) -> RankingActivationJournalState:
    """The journal advanced past the transition the candidate captured."""
    return matching_activation_state(candidate).model_copy(
        update={"last_transition_id": "CRAT-" + "0" * 24}
    )


def stale_adoption_activation_state(
    candidate: RankingRollbackReviewCandidate,
) -> RankingActivationJournalState:
    return matching_activation_state(candidate).model_copy(
        update={"adoption_id": "FSA-" + "0" * 24}
    )


def stale_gate_activation_state(
    candidate: RankingRollbackReviewCandidate,
) -> RankingActivationJournalState:
    return matching_activation_state(candidate).model_copy(
        update={"source_gate_id": "CRRG-" + "0" * 24}
    )


def rolled_back_activation_state(
    candidate: RankingRollbackReviewCandidate,
) -> RankingActivationJournalState:
    """Journal already left SHADOW_ACTIVE: REQUEST_ROLLBACK is no longer legal."""
    return matching_activation_state(candidate).model_copy(
        update={
            "current_state": RankingRolloutActivationState.ROLLBACK_REQUESTED,
            "output_mode": RankingRolloutOutputMode.LEGACY_ONLY,
        }
    )


def record_action(
    journal_path: Path,
    candidate: RankingRollbackReviewCandidate,
    action: RollbackAuthorizationAction | str,
    *,
    operator_name: str,
    reason: str = "reviewed",
    now: datetime = P8Z_NOW,
    policy: RollbackAuthorizationPolicy | None = None,
):
    state = replay_rollback_authorization_journal(journal_path)
    evidence = build_rollback_authorization_action(
        candidate,
        RollbackAuthorizationAction(action),
        now=now,
        operator_name=operator_name,
        reason=reason,
        journal_state=state,
        policy=policy,
    )
    append_rollback_authorization_action(journal_path, evidence)
    return evidence


def authorize(
    journal_path: Path,
    candidate: RankingRollbackReviewCandidate,
    *,
    now: datetime = P8Z_NOW,
    policy: RollbackAuthorizationPolicy | None = None,
):
    """Two distinct operators approve, reaching the AUTHORIZED lifecycle."""
    record_action(
        journal_path, candidate, "APPROVE", operator_name="alice", now=now, policy=policy
    )
    record_action(
        journal_path,
        candidate,
        "APPROVE",
        operator_name="bob",
        now=now + timedelta(hours=1),
        policy=policy,
    )
    return replay_rollback_authorization_journal(journal_path)


__all__ = [
    "KST",
    "P8Z_NOW",
    "rollback_candidate",
    "attention_candidate",
    "matching_activation_state",
    "stale_transition_activation_state",
    "stale_adoption_activation_state",
    "stale_gate_activation_state",
    "rolled_back_activation_state",
    "record_action",
    "authorize",
]
