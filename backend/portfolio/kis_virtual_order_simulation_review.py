"""P7C append-only operator review service."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    assert_simulation_downstream_ready,
    evaluate_simulation_review_readiness,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReviewDecision,
    StoredVirtualOrderSimulation,
    VirtualOrderSimulationReview,
)


class VirtualOrderSimulationReviewError(RuntimeError):
    """Raised when a review request is malformed."""


async def submit_simulation_review(
    repository: Any,
    *,
    simulation_result_id: str,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
) -> VirtualOrderSimulationReview:
    normalized = (decision or "").strip().upper()
    try:
        parsed = SimulationReviewDecision(normalized)
    except ValueError as exc:
        raise VirtualOrderSimulationReviewError("P7C_REVIEW_INVALID_DECISION") from exc
    if not operator_name or not operator_name.strip():
        raise VirtualOrderSimulationReviewError("P7C_REVIEW_OPERATOR_REQUIRED")
    if not reason or not reason.strip():
        raise VirtualOrderSimulationReviewError("P7C_REVIEW_REASON_REQUIRED")
    return await repository.record_review(
        simulation_result_id,
        operator_name=operator_name,
        decision=parsed,
        reason=reason,
        now=now,
    )


def summarize_simulation_reviews(stored: StoredVirtualOrderSimulation) -> dict[str, Any]:
    return {
        "approved_count": sum(
            item.decision is SimulationReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is SimulationReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "total_reviews": len(stored.reviews),
        "reconciliation_count": len(stored.reconciliations),
        "readiness_outcome": evaluate_simulation_review_readiness(stored).value,
    }


def assert_simulation_review_approved(stored: StoredVirtualOrderSimulation) -> None:
    assert_simulation_downstream_ready(stored)
