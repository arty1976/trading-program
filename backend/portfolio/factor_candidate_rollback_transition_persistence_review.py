"""P9B post-apply operator review lifecycle for persisted P9A apply evidence.

Submitting a review records an append-only CONFIRM / DISPUTE / ACK decision; a
CONFIRM on an applied, undisputed transition also stores a P8U ``CONFIRM_ROLLBACK``
review candidate. No path grants rollback-execution or candidate-ranking-replacement
authority: ``ranking_replacement_blocked`` is always ``True`` and
``rollback_executed`` is always ``False``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    RollbackTransitionReview,
    RollbackTransitionReviewDecision,
    StoredRollbackTransitionApply,
)
from backend.portfolio.factor_candidate_rollback_transition_repository import (
    RollbackTransitionRepository,
)
from backend.portfolio.factor_candidate_rollback_transition_review_rules import (
    RollbackTransitionReviewPolicy,
    evaluate_rollback_transition_status,
)


class RollbackTransitionReviewError(RuntimeError):
    """Raised for P9B review lifecycle violations."""


async def submit_rollback_transition_review(
    session: AsyncSession,
    apply_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> RollbackTransitionReview:
    repository = RollbackTransitionRepository(session)
    review = await repository.record_review(
        apply_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
        policy=policy,
    )
    await session.flush()
    return review


def summarize_rollback_transition_apply(
    stored: StoredRollbackTransitionApply,
    *,
    policy: RollbackTransitionReviewPolicy | None = None,
) -> dict:
    status = evaluate_rollback_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    evidence = stored.evidence
    return {
        "apply_id": evidence.apply_id,
        "apply_mode": stored.apply_mode.value,
        "source_status": evidence.status.value,
        "evidence_status": status.value,
        "authorization_id": evidence.authorization_id,
        "candidate_id": evidence.candidate_id,
        "source_transition_id": evidence.source_transition_id,
        "applied_transition_id": evidence.applied_transition_id,
        "transition_applied": evidence.transition_applied,
        "lineage_length": len(stored.lineage),
        "review_count": len(stored.reviews),
        "confirmed": any(
            r.decision is RollbackTransitionReviewDecision.CONFIRM for r in stored.reviews
        ),
        "disputed": any(
            r.decision is RollbackTransitionReviewDecision.DISPUTE for r in stored.reviews
        ),
        "acknowledged": any(
            r.decision is RollbackTransitionReviewDecision.ACK for r in stored.reviews
        ),
        "confirm_candidate_count": len(stored.confirm_candidates),
        "ranking_replacement_blocked": True,
        "rollback_executed": False,
    }
