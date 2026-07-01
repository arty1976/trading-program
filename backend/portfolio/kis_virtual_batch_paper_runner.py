"""P7G deterministic P6A simulated-fill runner for a persisted P7F plan."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from backend.paper_trading.fill_engine import SimulatedFillEngine
from backend.paper_trading.ledger_models import (
    PaperMarketSnapshot,
    PaperOrder,
    PaperOrderLineage,
    PaperOrderSide,
    PaperOrderStatus,
)
from backend.portfolio.kis_virtual_batch_execution_contracts import (
    assert_execution_plan_safe,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    ExecutionPlanItem,
    ExecutionRollbackPolicy,
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperFillMode,
    BatchPaperRunItem,
    BatchPaperRunItemStatus,
    BatchPaperRunStatus,
    KisVirtualBatchPaperRun,
    batch_paper_run_item_fingerprint,
    batch_paper_run_ledger_fingerprint,
    kis_virtual_batch_paper_run_fingerprint,
)


class VirtualBatchPaperRunnerError(RuntimeError):
    """Raised when a P7F plan cannot be executed safely in paper mode."""


def run_virtual_batch_paper_plan(
    plan: KisVirtualBatchExecutionPlan,
    *,
    fill_mode: BatchPaperFillMode | str = BatchPaperFillMode.FULL,
    failure_index: int | None = None,
    now: datetime,
) -> KisVirtualBatchPaperRun:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualBatchPaperRunnerError("P7G_TIME_NOT_TIMEZONE_AWARE")
    try:
        assert_execution_plan_safe(plan)
    except Exception as exc:
        raise VirtualBatchPaperRunnerError("P7G_PLAN_UNSAFE") from exc
    if plan.status != "PLAN_CREATED":
        raise VirtualBatchPaperRunnerError("P7G_PLAN_NOT_CREATED")
    mode = BatchPaperFillMode(fill_mode)
    if failure_index is not None and not 0 <= failure_index < plan.item_count:
        raise VirtualBatchPaperRunnerError("P7G_FAILURE_INDEX_INVALID")
    effective_failure = 0 if mode is BatchPaperFillMode.FAIL and failure_index is None else failure_index
    first = _execute_once(plan, mode=mode, failure_index=effective_failure, now=now)
    replay = _execute_once(plan, mode=mode, failure_index=effective_failure, now=now)
    if first.ledger_fingerprint != replay.ledger_fingerprint:
        raise VirtualBatchPaperRunnerError("P7G_LEDGER_REPLAY_FINGERPRINT_MISMATCH")
    return first


def _execute_once(
    plan: KisVirtualBatchExecutionPlan,
    *,
    mode: BatchPaperFillMode,
    failure_index: int | None,
    now: datetime,
) -> KisVirtualBatchPaperRun:
    engine = SimulatedFillEngine()
    results: list[BatchPaperRunItem] = []
    had_failure = False
    for item in plan.ordered_items:
        injected_failure = item.execution_index == failure_index
        result, failed = _execute_item(
            plan, item, engine=engine, mode=mode, inject_failure=injected_failure, now=now
        )
        results.append(result)
        if not failed:
            continue
        had_failure = True
        if plan.rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE:
            results = [_rollback_item(existing, now=now) for existing in results[:-1]] + [result]
            for remaining in plan.ordered_items[item.execution_index + 1 :]:
                results.append(_empty_item(remaining, BatchPaperRunItemStatus.SKIPPED, now=now))
            break

    if had_failure:
        status = (
            BatchPaperRunStatus.ROLLED_BACK
            if plan.rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE
            else BatchPaperRunStatus.PARTIAL
        )
    else:
        status = BatchPaperRunStatus.COMPLETED
    if had_failure and all(
        item.status in {BatchPaperRunItemStatus.FAILED, BatchPaperRunItemStatus.SKIPPED}
        for item in results
    ):
        status = BatchPaperRunStatus.FAILED

    position: dict[str, int] = {}
    for planned, result in zip(plan.ordered_items, results, strict=True):
        position[planned.symbol] = position.get(planned.symbol, 0) + result.position_delta_quantity
    position = {key: value for key, value in sorted(position.items()) if value != 0}
    total_cash = sum((item.cash_impact_krw for item in results), Decimal("0"))
    ledger = batch_paper_run_ledger_fingerprint(
        plan.execution_plan_id, plan.paper_session_id, results
    )
    reasons = {
        BatchPaperRunStatus.COMPLETED: ["P7G_PAPER_RUN_COMPLETED"],
        BatchPaperRunStatus.PARTIAL: ["P7G_BEST_EFFORT_PARTIAL"],
        BatchPaperRunStatus.ROLLED_BACK: ["P7G_ALL_OR_NONE_ROLLED_BACK"],
        BatchPaperRunStatus.FAILED: ["P7G_PAPER_RUN_FAILED"],
    }[status]
    payload = {
        "execution_plan_id": plan.execution_plan_id,
        "paper_session_id": plan.paper_session_id,
        "status": status.value,
        "rollback_policy": plan.rollback_policy.value,
        "items": [item.model_dump(mode="json") for item in results],
        "executed_count": sum(
            item.status
            in {
                BatchPaperRunItemStatus.FILLED,
                BatchPaperRunItemStatus.PARTIAL,
                BatchPaperRunItemStatus.ROLLED_BACK,
            }
            for item in results
        ),
        "failed_count": sum(item.status is BatchPaperRunItemStatus.FAILED for item in results),
        "skipped_count": sum(item.status is BatchPaperRunItemStatus.SKIPPED for item in results),
        "total_cash_impact_krw": total_cash,
        "total_position_delta": position,
        "ledger_fingerprint": ledger,
        "replay_fingerprint": ledger,
        "reason_codes": reasons,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = kis_virtual_batch_paper_run_fingerprint(payload)
    return KisVirtualBatchPaperRun(
        paper_run_id="VPR-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        created_at=now,
        rollback_policy=plan.rollback_policy,
        items=results,
        **{key: value for key, value in payload.items() if key not in {"rollback_policy", "items"}},
    )


def _execute_item(
    plan: KisVirtualBatchExecutionPlan,
    item: ExecutionPlanItem,
    *,
    engine: SimulatedFillEngine,
    mode: BatchPaperFillMode,
    inject_failure: bool,
    now: datetime,
) -> tuple[BatchPaperRunItem, bool]:
    if inject_failure:
        return _empty_item(item, BatchPaperRunItemStatus.FAILED, now=now), True
    if mode is BatchPaperFillMode.CANCEL:
        return _empty_item(item, BatchPaperRunItemStatus.CANCELLED, now=now), True
    if mode is BatchPaperFillMode.EXPIRE:
        return _empty_item(item, BatchPaperRunItemStatus.EXPIRED, now=now), True

    order = PaperOrder(
        paper_order_id=item.planned_order_ref,
        symbol=item.symbol,
        strategy_id="p7g-batch-paper",
        as_of_date=now.date(),
        side=PaperOrderSide(item.side),
        status=PaperOrderStatus.ACTIVE,
        requested_quantity=item.quantity,
        filled_quantity=0,
        remaining_quantity=item.quantity,
        reference_price_krw=item.limit_price_krw,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(days=1),
        lineage=PaperOrderLineage(
            p5j_run_id="P7G-" + plan.execution_plan_id,
            p5j_output_fingerprint=plan.output_fingerprint,
            p5j_lineage_fingerprint=plan.replay_fingerprint,
            p5i_output_fingerprint=plan.output_fingerprint,
            p5i_summary_fingerprint=plan.replay_fingerprint,
            strategy_id="p7g-batch-paper",
        ),
        reason_codes=["P7G_BATCH_PAPER_EXECUTION"],
    )
    available = item.quantity
    if mode is BatchPaperFillMode.PARTIAL and item.quantity > 1:
        available = max(1, item.quantity // 2)
    market = PaperMarketSnapshot(
        symbol=item.symbol,
        as_of_date=now.date(),
        observed_at=now,
        reference_price_krw=item.limit_price_krw,
        available_quantity=available,
    )
    updated, fill = engine.simulate(order=order, market=market, fill_sequence=1, now=now)
    status = (
        BatchPaperRunItemStatus.FILLED
        if updated.status is PaperOrderStatus.FILLED
        else BatchPaperRunItemStatus.PARTIAL
    )
    position_delta = fill.quantity if item.side == "BUY" else -fill.quantity
    payload = {
        "item_index": item.execution_index,
        "planned_order_ref": item.planned_order_ref,
        "paper_order_id": item.planned_order_ref,
        "simulated_fill_id": fill.simulated_fill_id,
        "status": status.value,
        "cash_impact_krw": fill.net_cash_impact_krw,
        "position_delta_quantity": position_delta,
    }
    fingerprint = batch_paper_run_item_fingerprint(payload)
    return BatchPaperRunItem(
        item_fingerprint=fingerprint, created_at=now, **payload
    ), False


def _empty_item(
    item: ExecutionPlanItem,
    status: BatchPaperRunItemStatus,
    *,
    now: datetime,
) -> BatchPaperRunItem:
    payload = {
        "item_index": item.execution_index,
        "planned_order_ref": item.planned_order_ref,
        "paper_order_id": item.planned_order_ref,
        "simulated_fill_id": None,
        "status": status.value,
        "cash_impact_krw": Decimal("0"),
        "position_delta_quantity": 0,
    }
    fingerprint = batch_paper_run_item_fingerprint(payload)
    return BatchPaperRunItem(item_fingerprint=fingerprint, created_at=now, **payload)


def _rollback_item(item: BatchPaperRunItem, *, now: datetime) -> BatchPaperRunItem:
    if item.status not in {
        BatchPaperRunItemStatus.FILLED,
        BatchPaperRunItemStatus.PARTIAL,
    }:
        return item
    payload = item.model_dump(mode="python")
    payload.update(
        status=BatchPaperRunItemStatus.ROLLED_BACK,
        cash_impact_krw=Decimal("0"),
        position_delta_quantity=0,
        created_at=now,
    )
    payload.pop("item_fingerprint", None)
    fingerprint = batch_paper_run_item_fingerprint(payload)
    return BatchPaperRunItem(item_fingerprint=fingerprint, **payload)
