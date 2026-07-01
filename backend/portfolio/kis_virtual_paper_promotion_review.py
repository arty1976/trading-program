"""P7H append-only review helpers."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionReview,
    PaperRunReviewDecision,
)


class VirtualPaperPromotionReviewError(RuntimeError):
    """Raised when a P7H operator review request is invalid."""


async def submit_paper_run_review(
    repository: Any,
    *,
    paper_run_id: str,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
) -> PaperRunPromotionReview:
    try:
        parsed = PaperRunReviewDecision((decision or "").strip().upper())
    except ValueError as exc:
        raise VirtualPaperPromotionReviewError("P7H_REVIEW_INVALID_DECISION") from exc
    if not operator_name or not operator_name.strip():
        raise VirtualPaperPromotionReviewError("P7H_REVIEW_OPERATOR_REQUIRED")
    if not reason or not reason.strip():
        raise VirtualPaperPromotionReviewError("P7H_REVIEW_REASON_REQUIRED")
    return await repository.record_review(
        paper_run_id,
        operator_name=operator_name,
        decision=parsed,
        reason=reason,
        now=now,
    )


def summarize_paper_run_reviews(
    evidence: PaperRunPromotionEvidence,
    reviews: list[PaperRunPromotionReview],
) -> dict[str, Any]:
    return {
        "approved_count": sum(
            review.decision is PaperRunReviewDecision.APPROVED for review in reviews
        ),
        "rejected_count": sum(
            review.decision is PaperRunReviewDecision.REJECTED for review in reviews
        ),
        "total_reviews": len(reviews),
        "readiness_status": evidence.status.value,
        "paper_run_status": evidence.paper_run_status.value,
    }
