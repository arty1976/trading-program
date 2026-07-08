"""P9E post-close operator review lifecycle for persisted P9D apply evidence.

Submitting a review records an append-only ACK / DISPUTE decision. ACK notes that
an operator saw the close; DISPUTE marks it contested. Neither can un-append the
P8U transition -- the journal is append-only -- and neither grants rollback-execution
or candidate-ranking-replacement authority: ``ranking_replacement_blocked`` is
always ``True`` and ``rollback_executed`` is always ``False``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    CARRY_THROUGH_KEYS,
    ConfirmTransitionReview,
    ConfirmTransitionReviewDecision,
    StoredConfirmTransitionApply,
    confirm_transition_carry_through,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_confirm_transition_review_rules import (
    ConfirmTransitionReviewPolicy,
    evaluate_confirm_transition_status,
)


class ConfirmTransitionReviewError(RuntimeError):
    """Raised for P9E review lifecycle violations."""


async def submit_confirm_transition_review(
    session: AsyncSession,
    apply_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: ConfirmTransitionReviewPolicy | None = None,
) -> ConfirmTransitionReview:
    repository = ConfirmTransitionRepository(session)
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


def summarize_confirm_transition_apply(
    stored: StoredConfirmTransitionApply,
    *,
    policy: ConfirmTransitionReviewPolicy | None = None,
) -> dict:
    status = evaluate_confirm_transition_status(
        stored.evidence, stored.reviews, policy=policy
    )
    evidence = stored.evidence
    return {
        "apply_id": evidence.apply_id,
        "source_status": evidence.status.value,
        "evidence_status": status.value,
        "rollback_chain": confirm_transition_carry_through(evidence),
        "carry_through_complete": all(
            getattr(evidence, key, None) for key in CARRY_THROUGH_KEYS
        ),
        "source_transition_id": evidence.source_transition_id,
        "applied_transition_id": evidence.applied_transition_id,
        "transition_applied": evidence.transition_applied,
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
            r.decision is ConfirmTransitionReviewDecision.ACK for r in stored.reviews
        ),
        "disputed": any(
            r.decision is ConfirmTransitionReviewDecision.DISPUTE for r in stored.reviews
        ),
        "ranking_replacement_blocked": True,
        "rollback_executed": False,
    }
