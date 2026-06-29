"""Pure deterministic KPI calculations for P6D paper daily reports."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperOrderStatus,
    PaperPnLSnapshot,
)
from backend.paper_trading.report_models import PaperPerformanceMetrics


MONEY_QUANTUM = Decimal("0.01")
RATE_QUANTUM = Decimal("0.00000001")
RISK_GUARD_BLOCK_CODES = {
    "RISK_GUARD_FAIL",
    "RISK_GUARD_WARN_LIVE_AUTO_BLOCKED",
    "RISK_GUARD_BLOCKED",
    "RISK_GUARD_REJECTED",
}


class PaperPerformanceMetricError(RuntimeError):
    """Raised when a metric cannot be computed from reconciled paper evidence."""


def calculate_paper_performance_metrics(
    *,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
) -> PaperPerformanceMetrics:
    if ledger.starting_equity_krw <= 0:
        raise PaperPerformanceMetricError("PAPER_REPORT_STARTING_EQUITY_NOT_POSITIVE")
    if pnl.ledger_id != ledger.ledger_id:
        raise PaperPerformanceMetricError("PAPER_REPORT_PNL_LEDGER_MISMATCH")
    if pnl.ledger_output_fingerprint != ledger.output_fingerprint:
        raise PaperPerformanceMetricError("PAPER_REPORT_PNL_LINEAGE_MISMATCH")
    if ledger.network_calls != 0 or ledger.oms_submit_attempted or pnl.network_calls != 0:
        raise PaperPerformanceMetricError("PAPER_REPORT_SAFETY_BOUNDARY_OPEN")

    gross_notional = _money(
        sum((fill.gross_notional_krw for fill in ledger.fills), Decimal("0"))
    )
    requested_quantity = sum(order.requested_quantity for order in ledger.orders)
    filled_quantity = sum(order.filled_quantity for order in ledger.orders)
    order_count = len(ledger.orders)
    cancelled = sum(
        order.status is PaperOrderStatus.CANCELLED for order in ledger.orders
    )
    expired = sum(order.status is PaperOrderStatus.EXPIRED for order in ledger.orders)
    total_cost = _money(
        ledger.total_commission_krw
        + ledger.total_transaction_tax_krw
        + ledger.total_slippage_cost_krw
    )
    peak_equity = max(ledger.starting_equity_krw, pnl.equity_krw)
    drawdown = (
        Decimal("0")
        if peak_equity == 0
        else (peak_equity - pnl.equity_krw) / peak_equity
    )
    risk_guard_blocks = sum(
        1
        for order in ledger.orders
        if RISK_GUARD_BLOCK_CODES & set(order.reason_codes)
    )
    return PaperPerformanceMetrics(
        opening_cash_krw=_money(ledger.starting_cash_krw),
        closing_cash_krw=_money(ledger.cash_balance_krw),
        opening_position_value_krw=_money(
            ledger.starting_equity_krw - ledger.starting_cash_krw
        ),
        closing_position_value_krw=_money(pnl.position_market_value_krw),
        opening_equity_krw=_money(ledger.starting_equity_krw),
        closing_equity_krw=_money(pnl.equity_krw),
        realized_pnl_krw=_money(pnl.realized_pnl_krw),
        unrealized_pnl_krw=_money(pnl.unrealized_pnl_krw),
        net_pnl_krw=_money(pnl.net_pnl_krw),
        gross_pnl_before_costs_krw=_money(pnl.gross_pnl_before_costs_krw),
        total_return_rate=_rate(pnl.net_pnl_krw / ledger.starting_equity_krw),
        drawdown_rate=_rate(drawdown),
        gross_traded_notional_krw=gross_notional,
        turnover_rate=_rate(gross_notional / ledger.starting_equity_krw),
        commission_krw=_money(ledger.total_commission_krw),
        transaction_tax_krw=_money(ledger.total_transaction_tax_krw),
        slippage_cost_krw=_money(ledger.total_slippage_cost_krw),
        total_cost_krw=total_cost,
        order_count=order_count,
        filled_order_count=sum(
            order.status is PaperOrderStatus.FILLED for order in ledger.orders
        ),
        partially_filled_order_count=sum(
            order.status is PaperOrderStatus.PARTIALLY_FILLED
            for order in ledger.orders
        ),
        cancelled_order_count=cancelled,
        expired_order_count=expired,
        requested_quantity=requested_quantity,
        filled_quantity=filled_quantity,
        fill_ratio=(
            Decimal("0")
            if requested_quantity == 0
            else _rate(Decimal(filled_quantity) / Decimal(requested_quantity))
        ),
        cancel_expire_ratio=(
            Decimal("0")
            if order_count == 0
            else _rate(Decimal(cancelled + expired) / Decimal(order_count))
        ),
        risk_guard_block_count=risk_guard_blocks,
    )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _rate(value: Decimal) -> Decimal:
    return Decimal(value).quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP)
