"""P8S operator review lifecycle for persisted candidate canary execution evidence.

Submitting a review records an append-only APPROVED / REJECTED decision; the
summary reports the derived persistence status. Neither path grants any order,
paper-order, OMS-draft, or candidate-ranking-replacement authority:
``ranking_application_blocked`` is always ``True``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision,
    StoredCandidateCanaryExecution,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
    evaluate_canary_execution_status,
)


class CandidateCanaryExecutionReviewError(RuntimeError):
    """Raised for P8S review lifecycle violations."""


async def submit_candidate_canary_execution_review(
    session: AsyncSession,
    execution_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: CandidateCanaryExecutionReviewPolicy | None = None,
) -> CandidateCanaryExecutionReview:
    repository = CandidateCanaryExecutionRepository(session)
    review = await repository.record_review(
        execution_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )
    await session.flush()
    return review


def summarize_candidate_canary_execution(
    stored: StoredCandidateCanaryExecution,
    *,
    policy: CandidateCanaryExecutionReviewPolicy | None = None,
) -> dict:
    status = evaluate_canary_execution_status(
        stored.evidence, stored.reviews, policy=policy
    )
    evidence = stored.evidence
    return {
        "execution_id": evidence.execution_id,
        "source_status": evidence.status.value,
        "evidence_status": status.value,
        "review_count": len(stored.reviews),
        "approved": any(
            r.decision is CandidateCanaryExecutionReviewDecision.APPROVED
            for r in stored.reviews
        ),
        "rejected": any(
            r.decision is CandidateCanaryExecutionReviewDecision.REJECTED
            for r in stored.reviews
        ),
        "observation_day_count": evidence.observation_day_count,
        "breach_day_count": evidence.breach_day_count,
        "breach_day_ratio": format(evidence.breach_day_ratio.normalize(), "f"),
        "replay_parity_failure_count": evidence.replay_parity_failure_count,
        "breached_rule_count": sum(
            1
            for rule in evidence.aggregate_rollback_rule_summary
            if rule.breach_count > 0
        ),
        "ranking_application_blocked": True,
    }
