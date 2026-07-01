"""P7B bridge: BLOCKED P7A decision -> P6A simulated fill + ledger evidence.

The bridge never submits an order and never constructs a real KIS source,
client, or adapter.  It reuses the P6A cost/fill model to produce simulated
fills and a ledger-compatible cash/position delta, verifying determinism by
replaying the simulation.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from backend.paper_trading.cost_model import PaperCostModel
from backend.paper_trading.fill_engine import SimulatedFillEngine, SimulatedFillError
from backend.paper_trading.ledger_models import (
    PaperMarketSnapshot,
    PaperOrder,
    PaperOrderLineage,
    PaperOrderSide,
    PaperOrderStatus,
    SimulatedFill,
    paper_fingerprint,
)
from backend.portfolio.kis_virtual_order_contracts import (
    assert_virtual_order_decision_safe,
)
from backend.portfolio.kis_virtual_order_models import (
    ORDER_SUBMISSION_DISABLED_CODE,
    VirtualOrderBoundaryDecision,
    VirtualOrderBoundaryStatus,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KIS_VIRTUAL_ORDER_SIMULATION_SCHEMA_VERSION,
    KisVirtualOrderSimulationResult,
    LedgerDeltaEvidence,
    SimulatedFillSummary,
    SimulatedOrderStatus,
    SimulationFillMode,
    kis_virtual_order_simulation_fingerprint,
)


_STATUS_MAP = {
    PaperOrderStatus.FILLED: SimulatedOrderStatus.FILLED,
    PaperOrderStatus.PARTIALLY_FILLED: SimulatedOrderStatus.PARTIALLY_FILLED,
    PaperOrderStatus.CANCELLED: SimulatedOrderStatus.CANCELLED,
    PaperOrderStatus.EXPIRED: SimulatedOrderStatus.EXPIRED,
}


class VirtualOrderSimulationError(RuntimeError):
    """Raised when a P7B simulation cannot proceed safely."""


def simulate_virtual_order(
    decision: VirtualOrderBoundaryDecision,
    *,
    paper_session_id: str,
    fill_mode: SimulationFillMode,
    now: datetime,
    strategy_id: str = "kis-virtual-sim",
    cost_model: PaperCostModel | None = None,
) -> KisVirtualOrderSimulationResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualOrderSimulationError("SIMULATION_TIME_NOT_TIMEZONE_AWARE")
    _assert_decision_simulatable(decision)

    engine = SimulatedFillEngine(cost_model)
    order_seed = paper_fingerprint(
        {
            "boundary_decision_id": decision.decision_id,
            "paper_session_id": paper_session_id,
            "fill_mode": fill_mode.value,
            "symbol": decision.symbol,
            "side": decision.side.value,
            "quantity": decision.quantity,
        }
    )
    simulated_order_id = "PO-" + order_seed[:24]

    # Deterministic replay: run the simulation twice and require identical
    # ledger evidence before emitting the result.
    order_a, fills_a, ledger_a = _simulate_once(
        decision=decision,
        paper_session_id=paper_session_id,
        simulated_order_id=simulated_order_id,
        fill_mode=fill_mode,
        strategy_id=strategy_id,
        engine=engine,
        now=now,
    )
    _, _, ledger_b = _simulate_once(
        decision=decision,
        paper_session_id=paper_session_id,
        simulated_order_id=simulated_order_id,
        fill_mode=fill_mode,
        strategy_id=strategy_id,
        engine=engine,
        now=now,
    )
    if ledger_a["ledger_fingerprint"] != ledger_b["ledger_fingerprint"]:
        raise VirtualOrderSimulationError("SIMULATION_REPLAY_MISMATCH")

    order_status = _STATUS_MAP[order_a.status]
    payload = {
        "status": "COMPLETED",
        "environment": "virtual",
        "boundary_decision_id": decision.decision_id,
        "intent_fingerprint": decision.intent_fingerprint,
        "paper_session_id": paper_session_id,
        "simulated_order_id": simulated_order_id,
        "symbol": decision.symbol,
        "side": decision.side.value,
        "fill_mode": fill_mode.value,
        "order_status": order_status.value,
        "requested_quantity": order_a.requested_quantity,
        "limit_price_krw": str(decision.limit_price_krw),
        "filled_quantity": order_a.filled_quantity,
        "remaining_quantity": order_a.remaining_quantity,
        "fills": [item.model_dump(mode="json") for item in fills_a],
        "ledger": ledger_a,
        "replay_fingerprint": ledger_b["ledger_fingerprint"],
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = kis_virtual_order_simulation_fingerprint(payload)
    return KisVirtualOrderSimulationResult(
        simulation_id="VOS-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        created_at=now,
        side=PaperOrderSide(decision.side.value),
        fill_mode=fill_mode,
        order_status=order_status,
        fills=fills_a,
        ledger=LedgerDeltaEvidence.model_validate(ledger_a),
        **{
            key: value
            for key, value in payload.items()
            if key not in {"side", "fill_mode", "order_status", "fills", "ledger"}
        },
    )


def _assert_decision_simulatable(decision: VirtualOrderBoundaryDecision) -> None:
    try:
        assert_virtual_order_decision_safe(decision)
    except Exception as exc:
        raise VirtualOrderSimulationError("SIMULATION_DECISION_UNSAFE") from exc
    if decision.status is not VirtualOrderBoundaryStatus.BLOCKED:
        raise VirtualOrderSimulationError("SIMULATION_REQUIRES_BLOCKED_DECISION")
    if ORDER_SUBMISSION_DISABLED_CODE not in decision.reason_codes:
        raise VirtualOrderSimulationError("SIMULATION_MISSING_ORDER_SUBMISSION_DISABLED")
    if decision.submitted:
        raise VirtualOrderSimulationError("SIMULATION_DECISION_SUBMITTED")
    if (
        decision.order_endpoint_called
        or decision.signing_endpoint_called
        or decision.cash_order_endpoint_called
        or decision.oms_submit_attempted
    ):
        raise VirtualOrderSimulationError("SIMULATION_DECISION_ENDPOINT_CALLED")
    if decision.live_auto_enabled or decision.kis_real_order_enabled:
        raise VirtualOrderSimulationError("SIMULATION_DECISION_LIVE_FLAG")


def _simulate_once(
    *,
    decision: VirtualOrderBoundaryDecision,
    paper_session_id: str,
    simulated_order_id: str,
    fill_mode: SimulationFillMode,
    strategy_id: str,
    engine: SimulatedFillEngine,
    now: datetime,
) -> tuple[PaperOrder, list[SimulatedFillSummary], dict[str, Any]]:
    order = _build_active_order(
        decision=decision,
        simulated_order_id=simulated_order_id,
        strategy_id=strategy_id,
        now=now,
    )
    side = PaperOrderSide(decision.side.value)
    fills: list[SimulatedFillSummary] = []

    if fill_mode in {SimulationFillMode.CANCEL, SimulationFillMode.EXPIRE}:
        terminal = (
            PaperOrderStatus.CANCELLED
            if fill_mode is SimulationFillMode.CANCEL
            else PaperOrderStatus.EXPIRED
        )
        reason = (
            "SIMULATION_CANCELLED"
            if fill_mode is SimulationFillMode.CANCEL
            else "SIMULATION_EXPIRED"
        )
        order_final = PaperOrder.model_validate(
            order.model_copy(
                update={
                    "status": terminal,
                    "updated_at": now,
                    "reason_codes": sorted(set(order.reason_codes) | {reason}),
                }
            ).model_dump()
        )
    else:
        available = decision.quantity
        if fill_mode is SimulationFillMode.PARTIAL:
            available = decision.quantity // 2
            if available < 1:
                raise VirtualOrderSimulationError(
                    "SIMULATION_PARTIAL_REQUIRES_MULTIPLE_UNITS"
                )
        market = PaperMarketSnapshot(
            symbol=decision.symbol,
            as_of_date=order.as_of_date,
            observed_at=now,
            reference_price_krw=decision.limit_price_krw,
            available_quantity=available,
        )
        try:
            order_final, fill = engine.simulate(
                order=order,
                market=market,
                fill_sequence=1,
                now=now,
            )
        except SimulatedFillError as exc:
            raise VirtualOrderSimulationError(f"SIMULATION_FILL_FAILED:{exc}") from exc
        fills.append(_summarize_fill(fill))

    ledger = _ledger_evidence(
        paper_session_id=paper_session_id,
        simulated_order_id=simulated_order_id,
        symbol=decision.symbol,
        side=side,
        order_final=order_final,
        fills=fills,
    )
    return order_final, fills, ledger


def _build_active_order(
    *,
    decision: VirtualOrderBoundaryDecision,
    simulated_order_id: str,
    strategy_id: str,
    now: datetime,
) -> PaperOrder:
    lineage = PaperOrderLineage(
        p5j_run_id="P7B-SIM-" + decision.decision_id,
        p5j_output_fingerprint=decision.output_fingerprint,
        p5j_lineage_fingerprint=decision.intent_fingerprint,
        p5i_output_fingerprint=decision.output_fingerprint,
        p5i_summary_fingerprint=decision.intent_fingerprint,
        strategy_id=strategy_id,
    )
    return PaperOrder(
        paper_order_id=simulated_order_id,
        symbol=decision.symbol,
        strategy_id=strategy_id,
        as_of_date=now.date(),
        side=PaperOrderSide(decision.side.value),
        status=PaperOrderStatus.ACTIVE,
        requested_quantity=decision.quantity,
        filled_quantity=0,
        remaining_quantity=decision.quantity,
        reference_price_krw=decision.limit_price_krw,
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(days=1),
        lineage=lineage,
        reason_codes=["VIRTUAL_ORDER_SIMULATION"],
    )


def _summarize_fill(fill: SimulatedFill) -> SimulatedFillSummary:
    return SimulatedFillSummary(
        simulated_fill_id=fill.simulated_fill_id,
        fill_sequence=fill.fill_sequence,
        quantity=fill.quantity,
        execution_price_krw=fill.execution_price_krw,
        gross_notional_krw=fill.gross_notional_krw,
        commission_krw=fill.commission_krw,
        transaction_tax_krw=fill.transaction_tax_krw,
        slippage_cost_krw=fill.slippage_cost_krw,
        net_cash_impact_krw=fill.net_cash_impact_krw,
    )


def _ledger_evidence(
    *,
    paper_session_id: str,
    simulated_order_id: str,
    symbol: str,
    side: PaperOrderSide,
    order_final: PaperOrder,
    fills: list[SimulatedFillSummary],
) -> dict[str, Any]:
    filled_quantity = order_final.filled_quantity
    direction = 1 if side is PaperOrderSide.BUY else -1
    position_delta = direction * filled_quantity
    cash_impact = sum((item.net_cash_impact_krw for item in fills), Decimal("0"))
    gross_notional = sum((item.gross_notional_krw for item in fills), Decimal("0"))
    total_cost = sum(
        (
            item.commission_krw + item.transaction_tax_krw + item.slippage_cost_krw
            for item in fills
        ),
        Decimal("0"),
    )
    fingerprint = paper_fingerprint(
        {
            "schema_version": KIS_VIRTUAL_ORDER_SIMULATION_SCHEMA_VERSION,
            "paper_session_id": paper_session_id,
            "simulated_order_id": simulated_order_id,
            "symbol": symbol,
            "side": side.value,
            "filled_quantity": filled_quantity,
            "position_delta_quantity": position_delta,
            "cash_impact_krw": str(cash_impact),
            "gross_notional_krw": str(gross_notional),
            "total_cost_krw": str(total_cost),
            "fills": [
                {
                    "simulated_fill_id": item.simulated_fill_id,
                    "fill_sequence": item.fill_sequence,
                    "quantity": item.quantity,
                    "net_cash_impact_krw": str(item.net_cash_impact_krw),
                }
                for item in fills
            ],
        }
    )
    return {
        "symbol": symbol,
        "side": side.value,
        "filled_quantity": filled_quantity,
        "position_delta_quantity": position_delta,
        "cash_impact_krw": str(cash_impact),
        "gross_notional_krw": str(gross_notional),
        "total_cost_krw": str(total_cost),
        "ledger_fingerprint": fingerprint,
    }
