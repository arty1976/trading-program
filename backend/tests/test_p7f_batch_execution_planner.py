from __future__ import annotations

from datetime import datetime

import pytest

from backend.portfolio.kis_virtual_batch_execution_models import (
    ExecutionItemFailureAction,
    ExecutionRollbackPolicy,
)
from backend.portfolio.kis_virtual_batch_execution_planner import (
    VirtualOrderBatchExecutionPlanError,
    build_batch_execution_plan,
)
from backend.tests.p7a_fixtures import NOW
from backend.tests.p7f_fixtures import (
    fail_stored,
    not_ready_stored,
    ready_single_stored,
    ready_stored,
    review_only_stored,
)


def test_ready_batch_builds_plan():
    plan = build_batch_execution_plan(ready_stored(), now=NOW)
    assert plan.item_count == 2
    assert plan.submitted is False
    assert plan.paper_session_id.startswith("PS-")


def test_review_only_batch_blocked():
    with pytest.raises(VirtualOrderBatchExecutionPlanError) as exc:
        build_batch_execution_plan(review_only_stored(), now=NOW)
    assert "REVIEW_ONLY" in str(exc.value)


def test_not_ready_batch_blocked():
    with pytest.raises(VirtualOrderBatchExecutionPlanError) as exc:
        build_batch_execution_plan(not_ready_stored(), now=NOW)
    assert "NOT_READY" in str(exc.value)


def test_fail_batch_blocked():
    with pytest.raises(VirtualOrderBatchExecutionPlanError) as exc:
        build_batch_execution_plan(fail_stored(), now=NOW)
    assert "FAIL" in str(exc.value)


def test_sell_orders_before_buy():
    plan = build_batch_execution_plan(ready_stored(), now=NOW)
    sides = [item.side for item in plan.ordered_items]
    assert sides == ["SELL", "BUY"]
    assert plan.ordered_items[0].execution_index == 0


def test_deterministic_plan_fingerprint():
    first = build_batch_execution_plan(ready_stored(), now=NOW)
    second = build_batch_execution_plan(ready_stored(), now=NOW)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.execution_plan_id == second.execution_plan_id


def test_custom_paper_session_id_used():
    plan = build_batch_execution_plan(
        ready_stored(), paper_session_id="PS-" + "b" * 24, now=NOW
    )
    assert plan.paper_session_id == "PS-" + "b" * 24


def test_invalid_paper_session_id_rejected():
    with pytest.raises(VirtualOrderBatchExecutionPlanError):
        build_batch_execution_plan(
            ready_stored(), paper_session_id="not-a-session", now=NOW
        )


def test_all_or_none_rollback_policy():
    plan = build_batch_execution_plan(
        ready_stored(), rollback_policy=ExecutionRollbackPolicy.ALL_OR_NONE, now=NOW
    )
    assert all(
        item.on_failure is ExecutionItemFailureAction.ROLLBACK_ALL
        for item in plan.ordered_items
    )
    scenario = plan.partial_failure_scenarios[0]
    assert len(scenario.rolled_back_refs) == plan.item_count
    assert scenario.continued_refs == []


def test_best_effort_rollback_policy():
    plan = build_batch_execution_plan(
        ready_stored(), rollback_policy=ExecutionRollbackPolicy.BEST_EFFORT, now=NOW
    )
    assert all(
        item.on_failure is ExecutionItemFailureAction.SKIP_ITEM
        for item in plan.ordered_items
    )
    scenario = plan.partial_failure_scenarios[0]
    assert len(scenario.skipped_refs) == 1
    assert len(scenario.continued_refs) == plan.item_count - 1
    assert scenario.rolled_back_refs == []


def test_partial_failure_scenarios_cover_every_item():
    plan = build_batch_execution_plan(ready_stored(), now=NOW)
    assert len(plan.partial_failure_scenarios) == plan.item_count
    indices = [s.failed_execution_index for s in plan.partial_failure_scenarios]
    assert indices == list(range(plan.item_count))


def test_single_item_ready_batch_builds():
    plan = build_batch_execution_plan(ready_single_stored(), now=NOW)
    assert plan.item_count == 1


def test_naive_now_rejected():
    with pytest.raises(VirtualOrderBatchExecutionPlanError):
        build_batch_execution_plan(ready_stored(), now=datetime(2026, 7, 1, 17, 0))
