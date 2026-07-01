from __future__ import annotations

from backend.portfolio.kis_virtual_batch_execution_models import ExecutionRollbackPolicy
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperFillMode,
    BatchPaperRunItemStatus,
    BatchPaperRunStatus,
)
from backend.portfolio.kis_virtual_batch_paper_runner import run_virtual_batch_paper_plan
from backend.tests.p7g_fixtures import P7G_NOW, execution_plan


def test_full_run_completes_in_plan_order():
    plan = execution_plan()
    run = run_virtual_batch_paper_plan(plan, fill_mode="FULL", now=P7G_NOW)
    assert run.status is BatchPaperRunStatus.COMPLETED
    assert [item.planned_order_ref for item in run.items] == [
        item.planned_order_ref for item in plan.ordered_items
    ]
    assert [item.side for item in plan.ordered_items] == ["SELL", "BUY"]
    assert all(item.status is BatchPaperRunItemStatus.FILLED for item in run.items)


def test_partial_fill_mode_records_partial_fill():
    run = run_virtual_batch_paper_plan(
        execution_plan(), fill_mode=BatchPaperFillMode.PARTIAL, now=P7G_NOW
    )
    assert run.status is BatchPaperRunStatus.COMPLETED
    assert BatchPaperRunItemStatus.PARTIAL in {item.status for item in run.items}


def test_all_or_none_failure_rolls_back_prior_items():
    plan = execution_plan()
    assert plan.rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE
    run = run_virtual_batch_paper_plan(
        plan, fill_mode=BatchPaperFillMode.FAIL, failure_index=1, now=P7G_NOW
    )
    assert run.status is BatchPaperRunStatus.ROLLED_BACK
    assert [item.status for item in run.items] == [
        BatchPaperRunItemStatus.ROLLED_BACK,
        BatchPaperRunItemStatus.FAILED,
    ]
    assert run.total_cash_impact_krw == 0
    assert run.total_position_delta == {}


def test_best_effort_failure_continues_and_is_partial():
    plan = execution_plan(best_effort=True)
    run = run_virtual_batch_paper_plan(
        plan, fill_mode=BatchPaperFillMode.FAIL, failure_index=0, now=P7G_NOW
    )
    assert run.status is BatchPaperRunStatus.PARTIAL
    assert [item.status for item in run.items] == [
        BatchPaperRunItemStatus.FAILED,
        BatchPaperRunItemStatus.FILLED,
    ]


def test_runner_is_deterministic():
    plan = execution_plan()
    first = run_virtual_batch_paper_plan(plan, now=P7G_NOW)
    second = run_virtual_batch_paper_plan(plan, now=P7G_NOW)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.ledger_fingerprint == second.replay_fingerprint
