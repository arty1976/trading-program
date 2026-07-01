"""P7H fail-closed source, evidence, and downstream contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_contracts import (
    assert_execution_plan_persistable,
    assert_paper_run_persistable,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    KisVirtualBatchPaperRun,
)
from backend.portfolio.kis_virtual_batch_paper_reconciliation import (
    reconcile_virtual_batch_paper_run,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionStatus,
    StoredPaperRunPromotion,
    paper_run_promotion_fingerprint,
)


class VirtualPaperPromotionContractError(RuntimeError):
    """Raised when a P7H source or promotion artifact is unsafe."""


def assert_paper_run_promotion_source_safe(
    plan: KisVirtualBatchExecutionPlan,
    run: KisVirtualBatchPaperRun,
) -> None:
    try:
        assert_execution_plan_persistable(plan)
        assert_paper_run_persistable(plan, run)
        reconcile_virtual_batch_paper_run(plan, run)
        assert_virtual_order_safe(plan.model_dump(mode="json"))
        assert_virtual_order_safe(run.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualPaperPromotionContractError("P7H_SOURCE_UNSAFE") from exc
    if run.execution_plan_id != plan.execution_plan_id:
        raise VirtualPaperPromotionContractError("P7H_EXECUTION_PLAN_LINEAGE_MISMATCH")
    if run.paper_session_id != plan.paper_session_id:
        raise VirtualPaperPromotionContractError("P7H_PAPER_SESSION_LINEAGE_MISMATCH")


def assert_paper_run_promotion_evidence_safe(
    evidence: PaperRunPromotionEvidence,
) -> None:
    try:
        validated = PaperRunPromotionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_virtual_order_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualPaperPromotionContractError("P7H_PROMOTION_UNSAFE") from exc
    if paper_run_promotion_fingerprint(evidence) != evidence.output_fingerprint:
        raise VirtualPaperPromotionContractError("P7H_PROMOTION_FINGERPRINT_MISMATCH")
    if evidence.ledger_fingerprint != evidence.replay_fingerprint:
        raise VirtualPaperPromotionContractError("P7H_LEDGER_REPLAY_MISMATCH")
    if any(
        (
            evidence.submitted,
            evidence.order_endpoint_called,
            evidence.signing_endpoint_called,
            evidence.cash_order_endpoint_called,
            evidence.oms_submit_attempted,
            evidence.live_auto_enabled,
            evidence.kis_real_order_enabled,
        )
    ):
        raise VirtualPaperPromotionContractError("P7H_EXECUTION_FLAG_FORBIDDEN")


def assert_paper_run_promotion_ready(stored: StoredPaperRunPromotion) -> None:
    assert_paper_run_promotion_evidence_safe(stored.evidence)
    if stored.evidence.status is not PaperRunPromotionStatus.READY:
        raise VirtualPaperPromotionContractError("P7H_PROMOTION_NOT_READY")
