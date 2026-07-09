"""P9J post-reset operator review lifecycle for persisted P9I evidence."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    RESET_CARRY_THROUGH_KEYS,
    ResetTransitionReview,
    ResetTransitionReviewDecision,
    StoredResetTransitionApply,
    reset_transition_carry_through,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)
from backend.portfolio.factor_candidate_reset_transition_review_rules import (
    ResetTransitionReviewPolicy,
    evaluate_reset_transition_status,
)


class ResetTransitionReviewError(RuntimeError):
    """Raised for P9J review lifecycle violations."""


async def submit_reset_transition_review(
    session: AsyncSession,
    apply_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: ResetTransitionReviewPolicy | None = None,
) -> ResetTransitionReview:
    repository = ResetTransitionRepository(session)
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


def summarize_reset_transition_apply(
    stored: StoredResetTransitionApply,
    *,
    policy: ResetTransitionReviewPolicy | None = None,
) -> dict:
    status = evaluate_reset_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    evidence = stored.evidence
    return {
        "apply_id": evidence.apply_id,
        "source_status": evidence.status.value,
        "evidence_status": status.value,
        "reset_chain": reset_transition_carry_through(evidence),
        "carry_through_complete": all(
            getattr(evidence, key, None) for key in RESET_CARRY_THROUGH_KEYS
        ),
        "close_apply_id": evidence.close_apply_id,
        "authorization_id": evidence.authorization_id,
        "source_activation_transition_id": evidence.source_activation_transition_id,
        "current_activation_transition_id": evidence.current_activation_transition_id,
        "applied_transition_id": evidence.applied_transition_id,
        "transition_applied": evidence.transition_applied,
        "reset_applied": evidence.reset_applied,
        "resulting_activation_state": (
            evidence.resulting_activation_state.value
            if evidence.resulting_activation_state
            else None
        ),
        "resulting_output_mode": (
            evidence.resulting_output_mode.value
            if evidence.resulting_output_mode
            else None
        ),
        "transition_lineage_length": len(stored.transition_lineage),
        "authorization_lineage_length": len(stored.authorization_lineage),
        "approver_names": list(evidence.approver_names),
        "review_count": len(stored.reviews),
        "acknowledged": any(
            r.decision is ResetTransitionReviewDecision.ACK for r in stored.reviews
        ),
        "disputed": any(
            r.decision is ResetTransitionReviewDecision.DISPUTE for r in stored.reviews
        ),
        "rollback_executed": False,
        "rollback_execution_allowed": False,
        "ranking_replacement_blocked": True,
        "order_oms_kis_calls": 0,
    }
