"""Deterministic partial/full simulated fill engine for P6A."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.paper_trading.cost_model import PaperCostModel
from backend.paper_trading.ledger_models import (
    PaperMarketSnapshot,
    PaperOrder,
    PaperOrderStatus,
    SimulatedFill,
    TERMINAL_PAPER_ORDER_STATUSES,
    paper_fingerprint,
)


class SimulatedFillError(RuntimeError):
    """Raised when a paper order cannot receive a deterministic fill."""


class SimulatedFillEngine:
    def __init__(self, cost_model: PaperCostModel | None = None) -> None:
        self.cost_model = cost_model or PaperCostModel()

    def simulate(
        self,
        *,
        order: PaperOrder,
        market: PaperMarketSnapshot,
        fill_sequence: int,
        now: datetime,
        max_fill_quantity: int | None = None,
    ) -> tuple[PaperOrder, SimulatedFill]:
        if order.status in TERMINAL_PAPER_ORDER_STATUSES:
            raise SimulatedFillError("PAPER_ORDER_TERMINAL")
        if order.status not in {
            PaperOrderStatus.ACTIVE,
            PaperOrderStatus.PARTIALLY_FILLED,
        }:
            raise SimulatedFillError("PAPER_ORDER_NOT_ACTIVE")
        if market.network_calls != 0:
            raise SimulatedFillError("PAPER_MARKET_NETWORK_CALLS_NOT_ZERO")
        if market.symbol != order.symbol or market.as_of_date != order.as_of_date:
            raise SimulatedFillError("PAPER_MARKET_LINEAGE_MISMATCH")
        if now.tzinfo is None or now.utcoffset() is None:
            raise SimulatedFillError("PAPER_FILL_TIME_NOT_TIMEZONE_AWARE")
        if now >= order.expires_at:
            raise SimulatedFillError("PAPER_ORDER_EXPIRED")
        if fill_sequence <= 0:
            raise SimulatedFillError("PAPER_FILL_SEQUENCE_INVALID")

        requested = order.remaining_quantity
        if max_fill_quantity is not None:
            if max_fill_quantity <= 0:
                raise SimulatedFillError("PAPER_FILL_QUANTITY_INVALID")
            requested = min(requested, max_fill_quantity)
        fill_quantity = min(requested, market.available_quantity)
        if fill_quantity <= 0:
            raise SimulatedFillError("PAPER_MARKET_LIQUIDITY_UNAVAILABLE")

        cost = self.cost_model.calculate(
            side=order.side,
            quantity=fill_quantity,
            reference_price_krw=market.reference_price_krw,
        )
        market_fingerprint = paper_fingerprint(market)
        fill_id = "SF-" + paper_fingerprint(
            {
                "paper_order_id": order.paper_order_id,
                "fill_sequence": fill_sequence,
                "quantity": fill_quantity,
                "market_fingerprint": market_fingerprint,
            }
        )[:24]
        fill = SimulatedFill(
            simulated_fill_id=fill_id,
            paper_order_id=order.paper_order_id,
            fill_sequence=fill_sequence,
            symbol=order.symbol,
            side=order.side,
            quantity=fill_quantity,
            reference_price_krw=cost.reference_price_krw,
            execution_price_krw=cost.execution_price_krw,
            gross_notional_krw=cost.gross_notional_krw,
            commission_krw=cost.commission_krw,
            transaction_tax_krw=cost.transaction_tax_krw,
            slippage_cost_krw=cost.slippage_cost_krw,
            net_cash_impact_krw=cost.net_cash_impact_krw,
            filled_at=now,
            market_input_fingerprint=market_fingerprint,
        )

        new_filled = order.filled_quantity + fill_quantity
        remaining = order.requested_quantity - new_filled
        gross = order.gross_filled_notional_krw + cost.gross_notional_krw
        average_fill_price = gross / new_filled
        status = (
            PaperOrderStatus.FILLED
            if remaining == 0
            else PaperOrderStatus.PARTIALLY_FILLED
        )
        updated = order.model_copy(
            update={
                "status": status,
                "filled_quantity": new_filled,
                "remaining_quantity": remaining,
                "average_fill_price_krw": average_fill_price,
                "gross_filled_notional_krw": gross,
                "commission_krw": order.commission_krw + cost.commission_krw,
                "transaction_tax_krw": (
                    order.transaction_tax_krw + cost.transaction_tax_krw
                ),
                "slippage_cost_krw": (
                    order.slippage_cost_krw + cost.slippage_cost_krw
                ),
                "net_cash_flow_krw": (
                    order.net_cash_flow_krw + cost.net_cash_impact_krw
                ),
                "updated_at": now,
                "reason_codes": sorted(
                    set(order.reason_codes)
                    | {
                        "SIMULATED_FILL",
                        "PAPER_ORDER_FILLED"
                        if status is PaperOrderStatus.FILLED
                        else "PAPER_ORDER_PARTIALLY_FILLED",
                    }
                ),
            }
        )
        return PaperOrder.model_validate(updated.model_dump()), fill
