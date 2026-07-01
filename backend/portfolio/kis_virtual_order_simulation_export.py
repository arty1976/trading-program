"""P7C secret-safe JSON and Markdown audit export."""

from __future__ import annotations

from typing import Any

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    evaluate_simulation_review_readiness,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    StoredVirtualOrderSimulation,
)


class VirtualOrderSimulationExportError(RuntimeError):
    """Raised when simulation evidence cannot be exported safely."""


def export_simulation_review_json(
    stored: StoredVirtualOrderSimulation,
) -> dict[str, Any]:
    bundle = {
        "schema_version": "p7c.v1",
        "readiness_outcome": evaluate_simulation_review_readiness(stored).value,
        "virtual_order_simulation": stored.model_dump(mode="json"),
    }
    try:
        assert_paper_ledger_safe(bundle)
    except ValueError as exc:
        raise VirtualOrderSimulationExportError("P7C_EXPORT_UNSAFE") from exc
    return bundle


def render_simulation_review_markdown(
    stored: StoredVirtualOrderSimulation,
) -> str:
    assert_paper_ledger_safe(stored.model_dump(mode="json"))
    run = stored.simulation
    readiness = evaluate_simulation_review_readiness(stored)
    lines = [
        "# KIS Virtual Order Simulation Review",
        "",
        f"- Simulation result: `{run.simulation_result_id}`",
        f"- Status: {run.status}",
        f"- Paper session: `{run.paper_session_id}`",
        f"- Simulated order: `{run.simulated_order_id}`",
        f"- Symbol / side: {run.symbol} / {run.side}",
        f"- Fill mode / order status: {run.fill_mode} / {run.order_status}",
        f"- Quantity: {run.filled_quantity} / {run.quantity}",
        f"- Cash impact (KRW): {run.cash_impact_krw}",
        f"- Position delta: {run.position_delta_quantity}",
        f"- Readiness: **{readiness.value}**",
        "- Submitted: false",
        "- Order/signing/cash-order endpoints called: false",
        "- OMS submit attempted: false",
        "",
        "## Reconciliations",
        "",
    ]
    if stored.reconciliations:
        for item in stored.reconciliations:
            lines.append(
                f"- [{item.status.value}] `{item.reconciliation_id}`: "
                + ", ".join(item.reason_codes)
            )
    else:
        lines.append("- None")
    lines.extend(["", "## Operator reviews", ""])
    if stored.reviews:
        for item in stored.reviews:
            lines.append(
                f"- [{item.decision.value}] {item.operator_name} "
                f"@ {item.reviewed_at.isoformat()} — {item.reason}"
            )
    else:
        lines.append("- None")
    lines.append("")
    return "\n".join(lines)
