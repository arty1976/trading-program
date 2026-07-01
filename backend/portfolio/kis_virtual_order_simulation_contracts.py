"""P7B fail-closed contracts and operator-safe export for order simulation."""

from __future__ import annotations

from typing import Any

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)


class VirtualOrderSimulationContractError(RuntimeError):
    """Raised when a P7B simulation result is unsafe or self-inconsistent."""


def assert_simulation_safe(result: KisVirtualOrderSimulationResult) -> None:
    try:
        validated = KisVirtualOrderSimulationResult.model_validate(
            result.model_dump(mode="python")
        )
        assert_paper_ledger_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOrderSimulationContractError("SIMULATION_INVALID") from exc
    if result.environment != "virtual":
        raise VirtualOrderSimulationContractError("SIMULATION_ENVIRONMENT_UNSAFE")
    if result.submitted:
        raise VirtualOrderSimulationContractError("SIMULATION_SUBMITTED")
    if result.order_endpoint_called:
        raise VirtualOrderSimulationContractError("SIMULATION_ORDER_ENDPOINT_CALLED")
    if result.signing_endpoint_called:
        raise VirtualOrderSimulationContractError("SIMULATION_SIGNING_ENDPOINT_CALLED")
    if result.cash_order_endpoint_called:
        raise VirtualOrderSimulationContractError("SIMULATION_CASH_ORDER_ENDPOINT_CALLED")
    if result.oms_submit_attempted:
        raise VirtualOrderSimulationContractError("SIMULATION_OMS_SUBMIT_ATTEMPTED")
    if result.live_auto_enabled or result.kis_real_order_enabled:
        raise VirtualOrderSimulationContractError("SIMULATION_LIVE_FLAG_ENABLED")
    if result.replay_fingerprint != result.ledger.ledger_fingerprint:
        raise VirtualOrderSimulationContractError("SIMULATION_REPLAY_MISMATCH")


def export_simulation_json(result: KisVirtualOrderSimulationResult) -> dict[str, Any]:
    assert_simulation_safe(result)
    bundle = {
        "schema_version": result.schema_version,
        "kis_virtual_order_simulation": result.model_dump(mode="json"),
    }
    assert_paper_ledger_safe(bundle)
    return bundle


def render_simulation_markdown(result: KisVirtualOrderSimulationResult) -> str:
    assert_simulation_safe(result)
    lines: list[str] = []
    lines.append("# KIS Virtual Order Simulation")
    lines.append("")
    lines.append(f"- Simulation ID: `{result.simulation_id}`")
    lines.append(f"- Boundary decision: `{result.boundary_decision_id}`")
    lines.append(f"- Paper session: `{result.paper_session_id}`")
    lines.append(f"- Simulated order: `{result.simulated_order_id}`")
    lines.append(f"- Symbol/side: {result.symbol} {result.side.value}")
    lines.append(f"- Fill mode: {result.fill_mode.value}")
    lines.append(f"- Order status: **{result.order_status.value}**")
    lines.append(
        f"- Quantity: requested {result.requested_quantity}, "
        f"filled {result.filled_quantity}, remaining {result.remaining_quantity}"
    )
    lines.append(f"- Created at: {result.created_at.isoformat()}")
    lines.append("")
    lines.append("## Ledger delta evidence")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Position delta (qty) | {result.ledger.position_delta_quantity} |")
    lines.append(f"| Cash impact (KRW) | {result.ledger.cash_impact_krw} |")
    lines.append(f"| Gross notional (KRW) | {result.ledger.gross_notional_krw} |")
    lines.append(f"| Total cost (KRW) | {result.ledger.total_cost_krw} |")
    lines.append(f"| Ledger fingerprint | `{result.ledger.ledger_fingerprint}` |")
    lines.append("")
    lines.append("## Simulated fills")
    lines.append("")
    if result.fills:
        for fill in result.fills:
            lines.append(
                f"- `{fill.simulated_fill_id}` seq {fill.fill_sequence}: "
                f"qty {fill.quantity} @ {fill.execution_price_krw} "
                f"(net {fill.net_cash_impact_krw})"
            )
    else:
        lines.append("- None")
    lines.append("")
    lines.append("## Submission boundary")
    lines.append("")
    lines.append(f"- Submitted: {str(result.submitted).lower()}")
    lines.append(f"- Order endpoint called: {str(result.order_endpoint_called).lower()}")
    lines.append(f"- Signing endpoint called: {str(result.signing_endpoint_called).lower()}")
    lines.append(f"- Cash order endpoint called: {str(result.cash_order_endpoint_called).lower()}")
    lines.append(f"- OMS submit attempted: {str(result.oms_submit_attempted).lower()}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(result.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(result.kis_real_order_enabled).lower()}")
    lines.append("")
    return "\n".join(lines)
