"""P7F fail-closed contracts and operator-safe export for execution plans."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
    kis_virtual_batch_execution_replay_fingerprint,
)


class VirtualOrderBatchExecutionContractError(RuntimeError):
    """Raised when a P7F execution plan is unsafe or self-inconsistent."""


def assert_execution_plan_safe(plan: KisVirtualBatchExecutionPlan) -> None:
    try:
        validated = KisVirtualBatchExecutionPlan.model_validate(
            plan.model_dump(mode="python")
        )
        assert_virtual_order_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_INVALID") from exc
    if plan.environment != "virtual":
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_ENVIRONMENT_UNSAFE")
    if plan.submitted:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_SUBMITTED")
    if plan.order_endpoint_called:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_ORDER_ENDPOINT_CALLED")
    if plan.signing_endpoint_called:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_SIGNING_ENDPOINT_CALLED")
    if plan.cash_order_endpoint_called:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_CASH_ORDER_ENDPOINT_CALLED")
    if plan.oms_submit_attempted:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_OMS_SUBMIT_ATTEMPTED")
    if plan.live_auto_enabled or plan.kis_real_order_enabled:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_LIVE_FLAG_ENABLED")
    if kis_virtual_batch_execution_replay_fingerprint(plan) != plan.replay_fingerprint:
        raise VirtualOrderBatchExecutionContractError("EXECUTION_PLAN_REPLAY_MISMATCH")


def export_execution_plan_json(plan: KisVirtualBatchExecutionPlan) -> dict[str, Any]:
    assert_execution_plan_safe(plan)
    bundle = {
        "schema_version": plan.schema_version,
        "kis_virtual_batch_execution_plan": plan.model_dump(mode="json"),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_execution_plan_markdown(plan: KisVirtualBatchExecutionPlan) -> str:
    assert_execution_plan_safe(plan)
    lines: list[str] = []
    lines.append("# KIS Virtual Batch Execution Plan")
    lines.append("")
    lines.append(f"- Execution plan ID: `{plan.execution_plan_id}`")
    lines.append(f"- Batch: `{plan.batch_id}`")
    lines.append(f"- Paper session: `{plan.paper_session_id}`")
    lines.append(f"- Portfolio snapshot: `{plan.portfolio_snapshot_id}`")
    lines.append(f"- Item count: {plan.item_count}")
    lines.append(f"- Rollback policy: {plan.rollback_policy.value}")
    lines.append(f"- Created at: {plan.created_at.isoformat()}")
    lines.append("")
    lines.append("## Ordered items (SELL before BUY)")
    lines.append("")
    lines.append("| # | Side | Symbol | Planned ref | On failure |")
    lines.append("| --- | --- | --- | --- | --- |")
    for item in plan.ordered_items:
        lines.append(
            f"| {item.execution_index} | {item.side} | {item.symbol} | "
            f"`{item.planned_order_ref}` | {item.on_failure.value} |"
        )
    lines.append("")
    lines.append("## Partial failure scenarios")
    lines.append("")
    for scenario in plan.partial_failure_scenarios:
        lines.append(
            f"- Fail @ {scenario.failed_execution_index} "
            f"(`{scenario.failed_client_intent_ref}`): "
            f"rolled_back={len(scenario.rolled_back_refs)}, "
            f"skipped={len(scenario.skipped_refs)}, "
            f"continued={len(scenario.continued_refs)}"
        )
    lines.append("")
    lines.append("## Submission boundary")
    lines.append("")
    lines.append(f"- Submitted: {str(plan.submitted).lower()}")
    lines.append(f"- Order endpoint called: {str(plan.order_endpoint_called).lower()}")
    lines.append(f"- Signing endpoint called: {str(plan.signing_endpoint_called).lower()}")
    lines.append(f"- Cash order endpoint called: {str(plan.cash_order_endpoint_called).lower()}")
    lines.append(f"- OMS submit attempted: {str(plan.oms_submit_attempted).lower()}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(plan.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(plan.kis_real_order_enabled).lower()}")
    lines.append("")
    return "\n".join(lines)
