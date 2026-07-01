from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_paper_promotion_gate import (
    VirtualPaperPromotionGateError,
    evaluate_paper_run_promotion,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
    PaperRunReviewDecision,
)
from backend.tests.p7h_fixtures import (
    P7H_NOW,
    completed_source,
    failed_source,
    operator_review,
    partial_source,
    review_for,
    rolled_back_source,
)


def test_missing_review_is_not_ready():
    plan, run = completed_source()
    evidence = evaluate_paper_run_promotion(plan, run, [], now=P7H_NOW)
    assert evidence.status is PaperRunPromotionStatus.NOT_READY
    assert evidence.reason_codes == ["P7H_OPERATOR_REVIEW_MISSING"]


def test_approved_completed_run_is_ready():
    plan, run = completed_source()
    evidence = evaluate_paper_run_promotion(
        plan, run, [operator_review()], now=P7H_NOW
    )
    assert evidence.status is PaperRunPromotionStatus.READY


def test_rejected_review_is_fail():
    plan, run = completed_source()
    evidence = evaluate_paper_run_promotion(
        plan,
        run,
        [operator_review(decision=PaperRunReviewDecision.REJECTED)],
        now=P7H_NOW,
    )
    assert evidence.status is PaperRunPromotionStatus.FAIL


@pytest.mark.parametrize("source", [partial_source, rolled_back_source, failed_source])
def test_non_completed_runs_are_blocked(source):
    plan, run = source()
    evidence = evaluate_paper_run_promotion(
        plan, run, [review_for(plan, run)], now=P7H_NOW
    )
    assert evidence.status is PaperRunPromotionStatus.FAIL
    assert run.status.value in evidence.reason_codes[0]


def test_ledger_replay_mismatch_fails_closed():
    plan, run = completed_source()
    unsafe = run.model_copy(update={"replay_fingerprint": "f" * 64})
    with pytest.raises(VirtualPaperPromotionGateError, match="SOURCE_UNSAFE"):
        evaluate_paper_run_promotion(plan, unsafe, [], now=P7H_NOW)


def test_lineage_mismatch_fails_closed():
    plan, run = completed_source()
    unsafe = run.model_copy(update={"paper_session_id": "PS-" + "f" * 24})
    with pytest.raises(VirtualPaperPromotionGateError, match="SOURCE_UNSAFE"):
        evaluate_paper_run_promotion(plan, unsafe, [], now=P7H_NOW)


@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
def test_true_execution_flags_fail_closed(field):
    plan, run = completed_source()
    unsafe = run.model_copy(update={field: True})
    with pytest.raises(VirtualPaperPromotionGateError, match="SOURCE_UNSAFE"):
        evaluate_paper_run_promotion(plan, unsafe, [], now=P7H_NOW)
