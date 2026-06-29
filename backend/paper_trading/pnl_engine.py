"""Realized/unrealized PnL snapshots for the P6A paper ledger."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    paper_fingerprint,
)


MONEY_QUANTUM = Decimal("0.01")


class PaperPnLError(RuntimeError):
    """Raised when mark-to-market inputs are incomplete or invalid."""


class PaperPnLEngine:
    def calculate(
        self,
        *,
        ledger: PaperLedgerSnapshot,
        now: datetime,
        mark_prices: dict[str, Decimal | int | str] | None = None,
    ) -> PaperPnLSnapshot:
        if ledger.network_calls != 0 or ledger.oms_submit_attempted:
            raise PaperPnLError("PAPER_LEDGER_SAFETY_BOUNDARY_OPEN")
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperPnLError("PAPER_PNL_TIME_NOT_TIMEZONE_AWARE")
        marks = {
            symbol: Decimal(str(value)) for symbol, value in (mark_prices or {}).items()
        }
        known_symbols = {position.symbol for position in ledger.positions}
        if set(marks) - known_symbols:
            raise PaperPnLError("PAPER_PNL_UNKNOWN_MARK_SYMBOL")

        market_value = Decimal("0")
        unrealized = Decimal("0")
        normalized_marks: dict[str, str] = {}
        for position in ledger.positions:
            mark = marks.get(position.symbol, position.mark_price_krw)
            if mark <= 0:
                raise PaperPnLError("PAPER_PNL_MARK_INVALID")
            normalized_marks[position.symbol] = str(mark)
            market_value += mark * position.quantity
            unrealized += (mark - position.average_cost_krw) * position.quantity

        market_value = _money(market_value)
        unrealized = _money(unrealized)
        equity = _money(ledger.cash_balance_krw + market_value)
        net_pnl = _money(equity - ledger.starting_equity_krw)
        total_costs = _money(
            ledger.total_commission_krw
            + ledger.total_transaction_tax_krw
            + ledger.total_slippage_cost_krw
        )
        gross_before_costs = _money(net_pnl + total_costs)
        output_payload = {
            "ledger_output_fingerprint": ledger.output_fingerprint,
            "marks": dict(sorted(normalized_marks.items())),
            "cash_balance_krw": str(ledger.cash_balance_krw),
            "position_market_value_krw": str(market_value),
            "equity_krw": str(equity),
            "realized_pnl_krw": str(ledger.realized_pnl_krw),
            "unrealized_pnl_krw": str(unrealized),
            "net_pnl_krw": str(net_pnl),
            "gross_pnl_before_costs_krw": str(gross_before_costs),
        }
        output_fingerprint = paper_fingerprint(output_payload)
        return PaperPnLSnapshot(
            snapshot_id="PNL-" + output_fingerprint[:24],
            ledger_id=ledger.ledger_id,
            ledger_output_fingerprint=ledger.output_fingerprint,
            as_of_date=ledger.as_of_date,
            created_at=now,
            cash_balance_krw=ledger.cash_balance_krw,
            position_market_value_krw=market_value,
            equity_krw=equity,
            realized_pnl_krw=ledger.realized_pnl_krw,
            unrealized_pnl_krw=unrealized,
            net_pnl_krw=net_pnl,
            gross_pnl_before_costs_krw=gross_before_costs,
            total_commission_krw=ledger.total_commission_krw,
            total_transaction_tax_krw=ledger.total_transaction_tax_krw,
            total_slippage_cost_krw=ledger.total_slippage_cost_krw,
            mark_prices_krw={
                symbol: Decimal(value) for symbol, value in normalized_marks.items()
            },
            output_fingerprint=output_fingerprint,
        )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
