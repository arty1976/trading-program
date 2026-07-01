"""P7G aggregate cash/position and replay reconciliation."""

from __future__ import annotations

from decimal import Decimal

from backend.portfolio.kis_virtual_batch_execution_models import KisVirtualBatchExecutionPlan
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperReconciliation,
    KisVirtualBatchPaperRun,
    batch_paper_run_ledger_fingerprint,
)


class VirtualBatchPaperReconciliationError(RuntimeError):
    """Raised when paper-run aggregates or lineage do not reconcile."""


def reconcile_virtual_batch_paper_run(
    plan: KisVirtualBatchExecutionPlan,
    run: KisVirtualBatchPaperRun,
) -> BatchPaperReconciliation:
    if run.execution_plan_id != plan.execution_plan_id:
        raise VirtualBatchPaperReconciliationError("P7G_PLAN_RUN_LINEAGE_MISMATCH")
    if run.paper_session_id != plan.paper_session_id:
        raise VirtualBatchPaperReconciliationError("P7G_PAPER_SESSION_MISMATCH")
    if len(run.items) != len(plan.ordered_items):
        raise VirtualBatchPaperReconciliationError("P7G_RUN_ITEM_COUNT_MISMATCH")
    for planned, actual in zip(plan.ordered_items, run.items, strict=True):
        if planned.execution_index != actual.item_index:
            raise VirtualBatchPaperReconciliationError("P7G_EXECUTION_ORDER_MISMATCH")
        if planned.planned_order_ref != actual.planned_order_ref:
            raise VirtualBatchPaperReconciliationError("P7G_PLANNED_ORDER_REF_MISMATCH")
    cash = sum((item.cash_impact_krw for item in run.items), Decimal("0"))
    positions: dict[str, int] = {}
    for planned, actual in zip(plan.ordered_items, run.items, strict=True):
        positions[planned.symbol] = positions.get(planned.symbol, 0) + actual.position_delta_quantity
    positions = {key: value for key, value in sorted(positions.items()) if value != 0}
    ledger = batch_paper_run_ledger_fingerprint(
        plan.execution_plan_id, plan.paper_session_id, run.items
    )
    if cash != run.total_cash_impact_krw:
        raise VirtualBatchPaperReconciliationError("P7G_CASH_AGGREGATE_MISMATCH")
    if positions != run.total_position_delta:
        raise VirtualBatchPaperReconciliationError("P7G_POSITION_AGGREGATE_MISMATCH")
    if ledger != run.ledger_fingerprint or ledger != run.replay_fingerprint:
        raise VirtualBatchPaperReconciliationError("P7G_LEDGER_REPLAY_FINGERPRINT_MISMATCH")
    return BatchPaperReconciliation(
        execution_plan_id=plan.execution_plan_id,
        paper_run_id=run.paper_run_id,
        cash_expected_krw=cash,
        cash_actual_krw=run.total_cash_impact_krw,
        position_expected=positions,
        position_actual=run.total_position_delta,
        ledger_fingerprint=run.ledger_fingerprint,
        replay_fingerprint=run.replay_fingerprint,
    )
