"""Deterministic P7H source runs and operator reviews."""

from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperFillMode,
)
from backend.portfolio.kis_virtual_batch_execution_repository import (
    VirtualBatchExecutionRepository,
)
from backend.portfolio.kis_virtual_batch_paper_runner import run_virtual_batch_paper_plan
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionReview,
    PaperRunReviewDecision,
    paper_run_promotion_review_fingerprint,
)
from backend.tests.p7g_fixtures import P7G_NOW, execution_plan


P7H_NOW = P7G_NOW


def completed_source():
    plan = execution_plan()
    run = run_virtual_batch_paper_plan(plan, fill_mode="FULL", now=P7H_NOW)
    return plan, run


def partial_source():
    plan = execution_plan(best_effort=True)
    run = run_virtual_batch_paper_plan(
        plan,
        fill_mode=BatchPaperFillMode.FAIL,
        failure_index=0,
        now=P7H_NOW,
    )
    return plan, run


def rolled_back_source():
    plan = execution_plan()
    run = run_virtual_batch_paper_plan(
        plan,
        fill_mode=BatchPaperFillMode.FAIL,
        failure_index=1,
        now=P7H_NOW,
    )
    return plan, run


def failed_source():
    plan = execution_plan()
    run = run_virtual_batch_paper_plan(
        plan,
        fill_mode=BatchPaperFillMode.FAIL,
        failure_index=0,
        now=P7H_NOW,
    )
    return plan, run


def operator_review(
    *,
    decision: PaperRunReviewDecision = PaperRunReviewDecision.APPROVED,
):
    plan, run = completed_source()
    return review_for(plan, run, decision=decision)


def review_for(
    plan,
    run,
    *,
    decision: PaperRunReviewDecision = PaperRunReviewDecision.APPROVED,
):
    payload = {
        "paper_run_id": run.paper_run_id,
        "execution_plan_id": plan.execution_plan_id,
        "operator_name": "paper-operator",
        "decision": decision.value,
        "reason": "reviewed deterministic paper run evidence",
        "reviewed_at": P7H_NOW,
    }
    fingerprint = paper_run_promotion_review_fingerprint(payload)
    return PaperRunPromotionReview(
        review_id="VPRV-" + fingerprint[:24],
        **payload,
    )


async def store_source(session, source=None):
    plan, run = source or completed_source()
    repository = VirtualBatchExecutionRepository(session)
    await repository.record_plan(plan, now=P7H_NOW)
    await repository.record_run(run, now=P7H_NOW)
    await session.flush()
    return plan, run
