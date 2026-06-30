"""P7A fail-closed contracts and operator-safe export for order boundary."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    assert_virtual_order_safe,
)


class VirtualOrderContractError(RuntimeError):
    """Raised when a P7A boundary decision is unsafe or self-inconsistent."""


def assert_virtual_order_decision_safe(decision: VirtualOrderBoundaryDecision) -> None:
    try:
        validated = VirtualOrderBoundaryDecision.model_validate(
            decision.model_dump(mode="python")
        )
        assert_virtual_order_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOrderContractError("VIRTUAL_ORDER_DECISION_INVALID") from exc
    if decision.environment != "virtual":
        raise VirtualOrderContractError("VIRTUAL_ORDER_ENVIRONMENT_UNSAFE")
    if decision.submitted:
        raise VirtualOrderContractError("VIRTUAL_ORDER_SUBMITTED")
    if decision.order_endpoint_called:
        raise VirtualOrderContractError("VIRTUAL_ORDER_ORDER_ENDPOINT_CALLED")
    if decision.signing_endpoint_called:
        raise VirtualOrderContractError("VIRTUAL_ORDER_SIGNING_ENDPOINT_CALLED")
    if decision.cash_order_endpoint_called:
        raise VirtualOrderContractError("VIRTUAL_ORDER_CASH_ORDER_ENDPOINT_CALLED")
    if decision.oms_submit_attempted:
        raise VirtualOrderContractError("VIRTUAL_ORDER_OMS_SUBMIT_ATTEMPTED")
    if decision.live_auto_enabled or decision.kis_real_order_enabled:
        raise VirtualOrderContractError("VIRTUAL_ORDER_LIVE_FLAG_ENABLED")


def export_virtual_order_json(decision: VirtualOrderBoundaryDecision) -> dict[str, Any]:
    assert_virtual_order_decision_safe(decision)
    bundle = {
        "schema_version": decision.schema_version,
        "kis_virtual_order_boundary": decision.model_dump(mode="json"),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_virtual_order_markdown(decision: VirtualOrderBoundaryDecision) -> str:
    assert_virtual_order_decision_safe(decision)
    lines: list[str] = []
    lines.append("# KIS Virtual Order Boundary Decision")
    lines.append("")
    lines.append(f"- Decision ID: `{decision.decision_id}`")
    lines.append(f"- Intent ref: `{decision.client_intent_ref}`")
    lines.append(f"- Symbol/side: {decision.symbol} {decision.side.value}")
    lines.append(f"- Quantity: {decision.quantity}")
    lines.append(f"- Limit price (KRW): {decision.limit_price_krw}")
    lines.append(f"- Intended notional (KRW): {decision.intended_notional_krw}")
    lines.append(f"- Portfolio snapshot: `{decision.portfolio_snapshot_id or 'n/a'}`")
    lines.append(f"- Status: **{decision.status.value}**")
    lines.append(f"- Reason codes: {', '.join(decision.reason_codes)}")
    lines.append(f"- Decided at: {decision.decided_at.isoformat()}")
    lines.append("")
    lines.append("## Submission boundary")
    lines.append("")
    lines.append(f"- Submitted: {str(decision.submitted).lower()}")
    lines.append(f"- Order endpoint called: {str(decision.order_endpoint_called).lower()}")
    lines.append(f"- Signing endpoint called: {str(decision.signing_endpoint_called).lower()}")
    lines.append(f"- Cash order endpoint called: {str(decision.cash_order_endpoint_called).lower()}")
    lines.append(f"- OMS submit attempted: {str(decision.oms_submit_attempted).lower()}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(decision.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(decision.kis_real_order_enabled).lower()}")
    lines.append("")
    return "\n".join(lines)
