"""P6I operator review service over the KIS virtual evidence repository."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_evidence_contracts import (
    KisVirtualEvidenceContractError,
    assert_kis_virtual_operator_review_approved,
    evaluate_kis_virtual_readiness,
)
from backend.portfolio.kis_virtual_evidence_models import (
    KisVirtualOperatorReview,
    OperatorDecision,
    StoredKisVirtualEvidence,
)
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)


VALID_DECISIONS = {decision.value for decision in OperatorDecision}


class KisVirtualOperatorReviewError(RuntimeError):
    """Raised when an operator review request is invalid."""


async def submit_operator_review(
    repository: KisVirtualEvidenceRepository,
    *,
    smoke_result_id: str,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
) -> KisVirtualOperatorReview:
    normalized = (decision or "").strip().upper()
    if normalized not in VALID_DECISIONS:
        raise KisVirtualOperatorReviewError("KIS_VIRTUAL_REVIEW_INVALID_DECISION")
    if not operator_name or not operator_name.strip():
        raise KisVirtualOperatorReviewError("KIS_VIRTUAL_REVIEW_OPERATOR_REQUIRED")
    if not reason or not reason.strip():
        raise KisVirtualOperatorReviewError("KIS_VIRTUAL_REVIEW_REASON_REQUIRED")
    return await repository.record_review(
        smoke_result_id,
        operator_name=operator_name,
        decision=OperatorDecision(normalized),
        reason=reason,
        now=now,
    )


def summarize_operator_reviews(stored: StoredKisVirtualEvidence) -> dict[str, Any]:
    return {
        "approved_count": len(stored.approved_reviews()),
        "rejected_count": len(stored.rejected_reviews()),
        "total_reviews": len(stored.reviews),
        "readiness_outcome": evaluate_kis_virtual_readiness(stored).value,
    }


def assert_operator_review_approved(stored: StoredKisVirtualEvidence) -> None:
    """Re-export of the contract gate for downstream callers."""
    try:
        assert_kis_virtual_operator_review_approved(stored)
    except KisVirtualEvidenceContractError:
        raise
