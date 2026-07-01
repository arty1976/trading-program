"""P7E append-only batch review and readiness helpers."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    assert_persisted_batch_downstream_ready,
    evaluate_persisted_batch_readiness,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchReviewDecision,
    StoredVirtualOrderBatch,
    VirtualOrderBatchReview,
)


class VirtualOrderBatchReviewError(RuntimeError):
    """Raised when a P7E batch review request is invalid."""


async def submit_batch_review(
    repository: Any,
    *,
    batch_id: str,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
) -> VirtualOrderBatchReview:
    try:
        parsed = BatchReviewDecision((decision or "").strip().upper())
    except ValueError as exc:
        raise VirtualOrderBatchReviewError("P7E_REVIEW_INVALID_DECISION") from exc
    if not operator_name or not operator_name.strip():
        raise VirtualOrderBatchReviewError("P7E_REVIEW_OPERATOR_REQUIRED")
    if not reason or not reason.strip():
        raise VirtualOrderBatchReviewError("P7E_REVIEW_REASON_REQUIRED")
    return await repository.record_review(
        batch_id,
        operator_name=operator_name,
        decision=parsed,
        reason=reason,
        now=now,
    )


def summarize_batch_reviews(stored: StoredVirtualOrderBatch) -> dict[str, Any]:
    return {
        "approved_count": sum(
            item.decision is BatchReviewDecision.APPROVED for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is BatchReviewDecision.REJECTED for item in stored.reviews
        ),
        "total_reviews": len(stored.reviews),
        "readiness_outcome": evaluate_persisted_batch_readiness(stored).value,
        "replay_status": stored.replay_audit.status.value,
    }


def assert_batch_review_ready(stored: StoredVirtualOrderBatch) -> None:
    assert_persisted_batch_downstream_ready(stored)
