"""P7D no-submit safety contracts and operator-safe exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    VirtualOrderBatchReadiness,
    VirtualOrderBatchReviewState,
    VirtualOrderBatchStatus,
)
from backend.portfolio.kis_virtual_order_contracts import (
    assert_virtual_order_decision_safe,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


class VirtualOrderBatchContractError(RuntimeError):
    """Raised when batch evidence is unsafe or not ready."""


def assert_virtual_order_batch_safe(batch: VirtualOrderBatch) -> None:
    try:
        validated = VirtualOrderBatch.model_validate(batch.model_dump(mode="python"))
        assert_virtual_order_safe(validated.model_dump(mode="json"))
        for item in validated.items:
            assert_virtual_order_decision_safe(item.boundary_decision)
    except Exception as exc:
        raise VirtualOrderBatchContractError("P7D_BATCH_UNSAFE") from exc
    if any(
        (
            batch.submitted,
            batch.order_endpoint_called,
            batch.signing_endpoint_called,
            batch.cash_order_endpoint_called,
            batch.oms_submit_attempted,
            batch.live_auto_enabled,
            batch.kis_real_order_enabled,
        )
    ):
        raise VirtualOrderBatchContractError("P7D_EXECUTION_FLAG_FORBIDDEN")
    if batch.impact.impact_fingerprint != batch.impact.replay_fingerprint:
        raise VirtualOrderBatchContractError("P7D_REPLAY_FINGERPRINT_MISMATCH")


def assert_batch_ready_for_simulation(batch: VirtualOrderBatch) -> None:
    assert_virtual_order_batch_safe(batch)
    if (
        batch.status is not VirtualOrderBatchStatus.BLOCKED
        or batch.readiness is not VirtualOrderBatchReadiness.READY_FOR_SIMULATION
    ):
        raise VirtualOrderBatchContractError("P7D_BATCH_NOT_READY_FOR_SIMULATION")


def assert_batch_ready_for_downstream(batch: VirtualOrderBatch) -> None:
    assert_batch_ready_for_simulation(batch)
    if (
        batch.operator_review_state is not VirtualOrderBatchReviewState.APPROVED
        or not batch.downstream_ready
    ):
        raise VirtualOrderBatchContractError("P7D_OPERATOR_REVIEW_MISSING")


def export_virtual_order_batch_json(batch: VirtualOrderBatch) -> dict[str, Any]:
    assert_virtual_order_batch_safe(batch)
    bundle = {
        "schema_version": batch.schema_version,
        "kis_virtual_order_batch": batch.model_dump(mode="json"),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_virtual_order_batch_markdown(batch: VirtualOrderBatch) -> str:
    assert_virtual_order_batch_safe(batch)
    lines = [
        "# KIS Virtual Order Batch Impact Gate",
        "",
        f"- Batch ID: `{batch.batch_id}`",
        f"- Source: {batch.source.value}",
        f"- Status: **{batch.status.value}**",
        f"- Readiness: **{batch.readiness.value}**",
        f"- Operator review: {batch.operator_review_state.value}",
        f"- Downstream ready: {str(batch.downstream_ready).lower()}",
        f"- Intents: {len(batch.items)}",
        f"- Batch notional (KRW): {batch.impact.batch_notional_krw}",
        f"- Turnover: {batch.impact.turnover_rate}",
        f"- Estimated commission/tax/slippage (KRW): "
        f"{batch.impact.estimated_commission_krw} / "
        f"{batch.impact.estimated_tax_krw} / "
        f"{batch.impact.estimated_slippage_krw}",
        f"- Net cash impact (KRW): {batch.impact.net_cash_impact_krw}",
        f"- Reasons: {', '.join(batch.reason_codes)}",
        "",
        "## Submission boundary",
        "",
        "- Submitted: false",
        "- Order endpoint called: false",
        "- Signing endpoint called: false",
        "- Cash-order endpoint called: false",
        "- OMS submit attempted: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Intents",
        "",
    ]
    for item in batch.items:
        lines.append(
            f"- `{item.intent.client_intent_ref}` {item.intent.symbol} "
            f"{item.intent.side.value} x {item.intent.quantity}: "
            f"{item.boundary_decision.status.value}"
        )
    lines.append("")
    return "\n".join(lines)
