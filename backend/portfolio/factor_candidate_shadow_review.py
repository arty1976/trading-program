"""P8O operator review helpers and concise rollout summaries."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    StoredCandidateShadowValidation,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)


async def submit_candidate_shadow_review(
    repository: CandidateShadowRepository,
    *,
    shadow_validation_id: str,
    operator_name: str,
    decision: CandidateShadowReviewDecision | str,
    reason: str,
    now: datetime,
) -> CandidateShadowReview:
    return await repository.record_review(
        shadow_validation_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )


def summarize_candidate_shadow_rollout(
    stored: StoredCandidateShadowValidation,
) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "shadow_validation_id": evidence.validation_id,
        "source_status": evidence.status.value,
        "rollout_status": stored.rollout_status.value,
        "rollout_reason_codes": stored.rollout_reason_codes,
        "candidate_count": evidence.candidate_count,
        "changed_symbol_count": evidence.changed_symbol_count,
        "top_n": evidence.top_n,
        "top_n_overlap_count": evidence.top_n_overlap,
        "sector_shift_count": sum(
            item.count_delta != 0 for item in stored.sector_shifts
        ) if evidence.sector_distribution_shift is not None else None,
        "approved_count": sum(
            item.decision is CandidateShadowReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is CandidateShadowReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "candidate_ranking_apply_allowed": False,
        "target_weight_generation_allowed": False,
        "order_intent_generation_allowed": False,
        "order_submission_allowed": False,
        "submitted": False,
        "network_calls": 0,
    }
