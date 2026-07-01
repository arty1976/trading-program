"""P7H operator-reviewed promotion gate for a P7G paper run."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperRunStatus,
    KisVirtualBatchPaperRun,
)
from backend.portfolio.kis_virtual_paper_promotion_contracts import (
    assert_paper_run_promotion_source_safe,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionReview,
    PaperRunPromotionStatus,
    PaperRunReviewDecision,
    paper_run_promotion_fingerprint,
)


class VirtualPaperPromotionGateError(RuntimeError):
    """Raised when P7H gate inputs cannot be evaluated safely."""


def evaluate_paper_run_promotion(
    plan: KisVirtualBatchExecutionPlan,
    run: KisVirtualBatchPaperRun,
    reviews: list[PaperRunPromotionReview],
    *,
    now: datetime,
) -> PaperRunPromotionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualPaperPromotionGateError("P7H_TIME_NOT_AWARE")
    try:
        assert_paper_run_promotion_source_safe(plan, run)
    except Exception as exc:
        raise VirtualPaperPromotionGateError("P7H_SOURCE_UNSAFE") from exc
    if any(
        review.paper_run_id != run.paper_run_id
        or review.execution_plan_id != plan.execution_plan_id
        for review in reviews
    ):
        raise VirtualPaperPromotionGateError("P7H_REVIEW_LINEAGE_MISMATCH")

    if run.status is not BatchPaperRunStatus.COMPLETED:
        status = PaperRunPromotionStatus.FAIL
        reasons = [f"P7H_PAPER_RUN_{run.status.value}_BLOCKED"]
    elif any(review.decision is PaperRunReviewDecision.REJECTED for review in reviews):
        status = PaperRunPromotionStatus.FAIL
        reasons = ["P7H_OPERATOR_REVIEW_REJECTED"]
    elif not any(review.decision is PaperRunReviewDecision.APPROVED for review in reviews):
        status = PaperRunPromotionStatus.NOT_READY
        reasons = ["P7H_OPERATOR_REVIEW_MISSING"]
    else:
        status = PaperRunPromotionStatus.READY
        reasons = [
            "P7H_COMPLETED_RECONCILIATION_PASS",
            "P7H_OPERATOR_REVIEW_APPROVED",
        ]

    payload = {
        "paper_run_id": run.paper_run_id,
        "execution_plan_id": plan.execution_plan_id,
        "paper_session_id": run.paper_session_id,
        "status": status.value,
        "paper_run_status": run.status.value,
        "item_count": len(run.items),
        "executed_count": run.executed_count,
        "failed_count": run.failed_count,
        "skipped_count": run.skipped_count,
        "total_cash_impact_krw": run.total_cash_impact_krw,
        "total_position_delta": run.total_position_delta,
        "ledger_fingerprint": run.ledger_fingerprint,
        "replay_fingerprint": run.replay_fingerprint,
        "reason_codes": reasons,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = paper_run_promotion_fingerprint(payload)
    return PaperRunPromotionEvidence(
        promotion_id="VPP-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        created_at=now,
        **payload,
    )
