"""P7F planner: turn a P7E READY batch into a deterministic execution plan.

Only a P7E ``StoredVirtualOrderBatch`` whose readiness evaluates to READY is
accepted (P7A_INTENTS REVIEW_ONLY, NOT_READY, FAIL, and UNSAFE are blocked).
The plan is evidence only: nothing is submitted and no order/hashkey/signing/
cash-order/OMS endpoint is contacted.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    virtual_order_batch_fingerprint,
)
from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    evaluate_persisted_batch_readiness,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchPersistenceReadiness,
    StoredVirtualOrderBatch,
)
from backend.portfolio.kis_virtual_order_models import (
    ORDER_SUBMISSION_DISABLED_CODE,
    VirtualOrderBoundaryStatus,
    virtual_order_decision_fingerprint,
    virtual_order_intent_fingerprint,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    ExecutionItemFailureAction,
    ExecutionPlanItem,
    ExecutionRollbackPolicy,
    KisVirtualBatchExecutionPlan,
    PartialFailureScenario,
    kis_virtual_batch_execution_fingerprint,
    kis_virtual_batch_execution_replay_fingerprint,
)


_SIDE_RANK = {"SELL": 0, "BUY": 1}


class VirtualOrderBatchExecutionPlanError(RuntimeError):
    """Raised when an execution plan cannot be produced fail-closed."""


def build_batch_execution_plan(
    stored: StoredVirtualOrderBatch,
    *,
    paper_session_id: str | None = None,
    rollback_policy: ExecutionRollbackPolicy = ExecutionRollbackPolicy.ALL_OR_NONE,
    now: datetime,
) -> KisVirtualBatchExecutionPlan:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_TIME_NOT_TIMEZONE_AWARE")

    readiness = evaluate_persisted_batch_readiness(stored)
    if readiness is not BatchPersistenceReadiness.READY:
        raise VirtualOrderBatchExecutionPlanError(
            f"EXECUTION_PLAN_BATCH_NOT_READY:{readiness.value}"
        )

    batch = stored.batch
    _reverify_batch(batch, stored)

    session_id = _resolve_session_id(batch, paper_session_id)
    ordered_items = _order_items(batch, session_id, rollback_policy)
    scenarios = _partial_failure_scenarios(ordered_items, rollback_policy)

    payload = {
        "status": "PLAN_CREATED",
        "environment": "virtual",
        "batch_id": batch.batch_id,
        "batch_output_fingerprint": batch.output_fingerprint,
        "portfolio_snapshot_id": batch.portfolio_snapshot_id,
        "paper_session_id": session_id,
        "item_count": len(ordered_items),
        "rollback_policy": rollback_policy.value,
        "ordered_items": [item.model_dump(mode="json") for item in ordered_items],
        "partial_failure_scenarios": [item.model_dump(mode="json") for item in scenarios],
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    replay_fingerprint = kis_virtual_batch_execution_replay_fingerprint(payload)
    payload["replay_fingerprint"] = replay_fingerprint
    output_fingerprint = kis_virtual_batch_execution_fingerprint(payload)
    return KisVirtualBatchExecutionPlan(
        execution_plan_id="VXP-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        created_at=now,
        rollback_policy=rollback_policy,
        ordered_items=ordered_items,
        partial_failure_scenarios=scenarios,
        **{
            key: value
            for key, value in payload.items()
            if key not in {"rollback_policy", "ordered_items", "partial_failure_scenarios"}
        },
    )


def _reverify_batch(batch: VirtualOrderBatch, stored: StoredVirtualOrderBatch) -> None:
    if virtual_order_batch_fingerprint(batch) != batch.output_fingerprint:
        raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_BATCH_FINGERPRINT_MISMATCH")
    if batch.batch_id != "VOBT-" + batch.output_fingerprint[:24]:
        raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_BATCH_ID_MISMATCH")

    audit = stored.replay_audit
    if not (
        audit.item_count_expected
        == audit.item_count_actual
        == len(batch.items)
    ):
        raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_ITEM_COUNT_MISMATCH")

    for item in batch.items:
        decision = item.boundary_decision
        if decision.status is not VirtualOrderBoundaryStatus.BLOCKED:
            raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_ITEM_NOT_BLOCKED")
        if ORDER_SUBMISSION_DISABLED_CODE not in decision.reason_codes:
            raise VirtualOrderBatchExecutionPlanError(
                "EXECUTION_PLAN_ITEM_MISSING_SUBMISSION_DISABLED"
            )
        if (
            decision.submitted
            or decision.order_endpoint_called
            or decision.signing_endpoint_called
            or decision.cash_order_endpoint_called
            or decision.oms_submit_attempted
            or decision.live_auto_enabled
            or decision.kis_real_order_enabled
        ):
            raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_ITEM_EXECUTION_FLAG")
        if virtual_order_decision_fingerprint(decision) != decision.output_fingerprint:
            raise VirtualOrderBatchExecutionPlanError(
                "EXECUTION_PLAN_ITEM_FINGERPRINT_MISMATCH"
            )


def _resolve_session_id(batch: VirtualOrderBatch, paper_session_id: str | None) -> str:
    if paper_session_id:
        candidate = paper_session_id.strip()
        if not _is_paper_session_id(candidate):
            raise VirtualOrderBatchExecutionPlanError("EXECUTION_PLAN_PAPER_SESSION_ID_INVALID")
        return candidate
    seed = paper_fingerprint(
        {
            "batch_id": batch.batch_id,
            "batch_output_fingerprint": batch.output_fingerprint,
        }
    )
    return "PS-" + seed[:24]


def _order_items(
    batch: VirtualOrderBatch,
    session_id: str,
    rollback_policy: ExecutionRollbackPolicy,
) -> list[ExecutionPlanItem]:
    failure_action = (
        ExecutionItemFailureAction.ROLLBACK_ALL
        if rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE
        else ExecutionItemFailureAction.SKIP_ITEM
    )
    indexed = list(enumerate(batch.items))
    ordered = sorted(
        indexed,
        key=lambda pair: (
            _SIDE_RANK[pair[1].intent.side.value],
            pair[1].intent.symbol,
            pair[0],
        ),
    )
    items: list[ExecutionPlanItem] = []
    for execution_index, (item_index, item) in enumerate(ordered):
        planned_ref = "PO-" + paper_fingerprint(
            {
                "paper_session_id": session_id,
                "batch_id": batch.batch_id,
                "client_intent_ref": item.intent.client_intent_ref,
                "symbol": item.intent.symbol,
                "side": item.intent.side.value,
            }
        )[:24]
        items.append(
            ExecutionPlanItem(
                execution_index=execution_index,
                item_index=item_index,
                client_intent_ref=item.intent.client_intent_ref,
                symbol=item.intent.symbol,
                side=item.intent.side.value,
                quantity=item.intent.quantity,
                limit_price_krw=item.intent.limit_price_krw,
                planned_order_ref=planned_ref,
                boundary_decision_id=item.boundary_decision.decision_id,
                boundary_output_fingerprint=item.boundary_decision.output_fingerprint,
                intent_fingerprint=virtual_order_intent_fingerprint(item.intent),
                notional_krw=item.impact.notional_krw,
                estimated_cash_impact_krw=item.impact.estimated_cash_impact_krw,
                position_delta_quantity=item.impact.position_delta_quantity,
                on_failure=failure_action,
            )
        )
    return items


def _partial_failure_scenarios(
    ordered_items: list[ExecutionPlanItem],
    rollback_policy: ExecutionRollbackPolicy,
) -> list[PartialFailureScenario]:
    refs = [item.planned_order_ref for item in ordered_items]
    scenarios: list[PartialFailureScenario] = []
    for index, item in enumerate(ordered_items):
        if rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE:
            scenarios.append(
                PartialFailureScenario(
                    failed_execution_index=index,
                    failed_client_intent_ref=item.client_intent_ref,
                    rolled_back_refs=list(refs),
                    skipped_refs=[],
                    continued_refs=[],
                )
            )
        else:
            scenarios.append(
                PartialFailureScenario(
                    failed_execution_index=index,
                    failed_client_intent_ref=item.client_intent_ref,
                    rolled_back_refs=[],
                    skipped_refs=[item.planned_order_ref],
                    continued_refs=[ref for ref in refs if ref != item.planned_order_ref],
                )
            )
    return scenarios


def _is_paper_session_id(value: str) -> bool:
    if not value.startswith("PS-") or len(value) != 27:
        return False
    suffix = value[3:]
    return len(suffix) == 24 and all(ch in "0123456789abcdef" for ch in suffix)
