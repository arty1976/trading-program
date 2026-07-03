"""P8O operator review lifecycle for candidate shadow validation evidence."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    StoredCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    CandidateShadowRolloutPolicy,
)


class CandidateShadowReviewError(RuntimeError):
    """Raised for P8O review lifecycle violations."""


async def submit_candidate_shadow_review(
    session: AsyncSession,
    shadow_validation_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: CandidateShadowRolloutPolicy | None = None,
) -> CandidateShadowReview:
    repository = CandidateShadowRepository(session)
    review = await repository.record_review(
        shadow_validation_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )
    await session.flush()
    return review


def summarize_candidate_shadow(
    stored: StoredCandidateShadowEvidence,
    *,
    policy: CandidateShadowRolloutPolicy | None = None,
) -> dict:
    from backend.portfolio.factor_candidate_shadow_rollout_rules import (
        evaluate_rollout_status,
    )

    status = evaluate_rollout_status(
        stored.evidence, stored.reviews, policy=policy
    )
    return {
        "shadow_validation_id": stored.evidence.validation_id,
        "source_status": stored.evidence.status.value,
        "evidence_status": status.value,
        "review_count": len(stored.reviews),
        "approved": any(
            r.decision is CandidateShadowReviewDecision.APPROVED
            for r in stored.reviews
        ),
        "rejected": any(
            r.decision is CandidateShadowReviewDecision.REJECTED
            for r in stored.reviews
        ),
        "candidate_count": stored.evidence.candidate_count,
        "changed_symbol_count": stored.evidence.changed_symbol_count,
        "top_n_overlap": stored.evidence.top_n_overlap,
    }
