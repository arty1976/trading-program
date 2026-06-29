from datetime import timedelta
from decimal import Decimal

import pytest

from backend.paper_trading.ledger_models import (
    PaperPosition,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine, PaperPnLError
from backend.trading.paper_e2e_models import (
    RedactedPreflightSummary,
    redacted_preflight_fingerprint,
)


def _filled_buy(p6a_result, p6a_engine_factory, p6a_market_factory, p6a_now):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=market,
        now=p6a_now,
    )
    engine.activate_order(order.paper_order_id, now=p6a_now)
    engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
        max_fill_quantity=10,
    )
    return engine.snapshot(), market


def test_buy_fill_updates_cash_position_and_cost_adjusted_pnl(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, _ = _filled_buy(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
    )

    assert ledger.cash_balance_krw == Decimal("99289538.45")
    assert ledger.positions[0].quantity == 10
    assert pnl.unrealized_pnl_krw == Decimal("-461.55")
    assert pnl.net_pnl_krw == Decimal("-461.55")
    assert pnl.gross_pnl_before_costs_krw == Decimal("0.00")


def test_higher_mark_creates_positive_unrealized_pnl(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, _ = _filled_buy(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
        mark_prices={"005930": Decimal("72000")},
    )

    assert pnl.unrealized_pnl_krw > 0
    assert pnl.net_pnl_krw == Decimal("9538.45")


def test_unknown_mark_symbol_is_rejected(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    ledger, _ = _filled_buy(
        p6a_result,
        p6a_engine_factory,
        p6a_market_factory,
        p6a_now,
    )
    with pytest.raises(PaperPnLError, match="UNKNOWN_MARK_SYMBOL"):
        PaperPnLEngine().calculate(
            ledger=ledger,
            now=p6a_now + timedelta(seconds=2),
            mark_prices={"000660": Decimal("200000")},
        )


def test_sell_fill_updates_position_cash_tax_and_realized_pnl(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    initial_position = PaperPosition(
        symbol="005930",
        quantity=20,
        average_cost_krw=Decimal("65000"),
        mark_price_krw=Decimal("71000"),
        market_value_krw=Decimal("1420000"),
        updated_at=p6a_now,
    )
    engine = p6a_engine_factory(
        starting_cash_krw=Decimal("50000000"),
        initial_positions=[initial_position],
    )
    payload = p6a_result.redacted_preflight.model_dump(
        mode="python",
        exclude={"summary_fingerprint"},
    )
    payload.update(
        {
            "side_hint": "SELL",
            "builder_notional_hint_krw": Decimal("710000"),
        }
    )
    payload["summary_fingerprint"] = redacted_preflight_fingerprint(payload)
    sell_preflight = RedactedPreflightSummary.model_validate(payload)
    market = p6a_market_factory()
    order = engine.create_order(
        preflight=sell_preflight,
        market=market,
        now=p6a_now,
    )
    engine.activate_order(order.paper_order_id, now=p6a_now)
    engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
    )
    ledger = engine.snapshot()
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
    )

    assert ledger.positions[0].quantity == 10
    assert ledger.total_transaction_tax_krw == Decimal("1277.36")
    assert ledger.realized_pnl_krw == Decimal("58261.19")
    assert pnl.realized_pnl_krw == ledger.realized_pnl_krw
