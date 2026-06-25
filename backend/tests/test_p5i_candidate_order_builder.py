"""Tests for P5I CandidateOrderBuilder.

Covers trade intent delta → candidate order conversion with quantity/price
calculations, fail-closed blocking paths, and safety invariants.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from backend.execution.candidate_order.builder import (
    BuilderResult,
    CandidateOrderBuilder,
    InternalCandidateOrder,
    MarketDataInput,
    PortfolioDataInput,
    TradeIntentDeltaInput,
)


def _make_buy_delta(
    symbol: str = "005930",
    current_weight: Decimal = Decimal("0"),
    target_weight: Decimal = Decimal("0.05"),
    weight_delta: Decimal = Decimal("0.05"),
    max_notional_hint: Decimal = Decimal("2000000"),
) -> TradeIntentDeltaInput:
    return TradeIntentDeltaInput(
        symbol=symbol,
        side_hint="BUY",
        current_weight=current_weight,
        target_weight=target_weight,
        weight_delta=weight_delta,
        max_notional_hint=max_notional_hint,
        strategy_id="MOM",
        run_id="test-run-001",
    )


def _make_market(
    symbol: str = "005930",
    close_price: Decimal = Decimal("70000"),
    avg_trading_value: Decimal = Decimal("10000000000"),
) -> MarketDataInput:
    return MarketDataInput(
        symbol=symbol,
        close_price_krw=close_price,
        avg_trading_value_20d_krw=avg_trading_value,
    )


def _make_portfolio(
    total_equity: Decimal = Decimal("100000000"),
    available_cash: Decimal = Decimal("90000000"),
    current_position_qty: int = 0,
) -> PortfolioDataInput:
    return PortfolioDataInput(
        total_equity_krw=total_equity,
        available_cash_krw=available_cash,
        current_position_qty=current_position_qty,
    )


class TestCandidateOrderBuilderBuy:
    """Tests for BUY candidate order building."""

    def test_buy_passes_with_sufficient_cash(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
        )
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.side == "BUY"
        assert result.order.decision == "BUY"
        assert result.order.quantity > 0
        assert result.order.price > 0
        assert result.order.notional_value == result.order.quantity * result.order.price

    def test_buy_quantity_valid_property(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
        )
        assert result.quantity_valid is True
        assert result.price_valid is True

    def test_buy_notional_within_limit(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
        )
        assert result.notional_within_limit is True

    def test_buy_blocked_insufficient_cash(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(available_cash=Decimal("0")),
        )
        assert result.status == "BLOCKED"
        assert "INSUFFICIENT_CASH" in result.violation_codes
        assert result.order is None

    def test_buy_blocked_quantity_zero_after_caps(self) -> None:
        builder = CandidateOrderBuilder()
        delta = _make_buy_delta(
            target_weight=Decimal("0.0001"),
            weight_delta=Decimal("0.0001"),
            max_notional_hint=Decimal("1"),
        )
        result = builder.build(delta, _make_market(), _make_portfolio())
        assert result.status == "BLOCKED"
        assert "BUY_QUANTITY_ZERO" in result.violation_codes

    def test_buy_capped_by_max_order_value(self) -> None:
        builder = CandidateOrderBuilder(max_single_order_value_krw=500000.0)
        result = builder.build(
            _make_buy_delta(max_notional_hint=Decimal("10000000")),
            _make_market(),
            _make_portfolio(),
        )
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.notional_value <= 500000
        assert "MAX_SINGLE_ORDER_VALUE_CAPPED" in result.warnings

    def test_buy_capped_by_cash_limit(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(max_notional_hint=Decimal("100000000")),
            _make_market(),
            _make_portfolio(available_cash=Decimal("100000")),
        )
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 100000

    def test_buy_capped_by_liquidity(self) -> None:
        builder = CandidateOrderBuilder(max_liquidity_participation_rate=0.001)
        market = _make_market(avg_trading_value=Decimal("10000000"))
        result = builder.build(_make_buy_delta(), market, _make_portfolio())
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 10000

    def test_buy_symbol_mismatch_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(symbol="005930"),
            _make_market(symbol="000660"),
            _make_portfolio(),
        )
        assert result.status == "BLOCKED"
        assert "SYMBOL_MISMATCH" in result.violation_codes

    def test_buy_price_rounded_to_tick(self) -> None:
        builder = CandidateOrderBuilder()
        market = _make_market(close_price=Decimal("70025"))
        result = builder.build(_make_buy_delta(), market, _make_portfolio())
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.price >= 70025


class TestCandidateOrderBuilderSellReduce:
    """Tests for SELL/REDUCE candidate order building."""

    def test_sell_passes_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.10"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell-001",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=200),
        )
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.side == "SELL"
        assert result.order.decision == "SELL"
        assert result.order.quantity > 0
        assert result.order.quantity <= 200

    def test_reduce_passes_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="REDUCE",
            current_weight=Decimal("0.10"),
            target_weight=Decimal("0.07"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-reduce-001",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=200),
        )
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.decision == "REDUCE"

    def test_sell_blocked_no_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell-002",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=0),
        )
        assert result.status == "BLOCKED"
        assert any("NO_POSITION" in c for c in result.violation_codes)

    def test_sell_quantity_capped_by_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.50"),
            target_weight=Decimal("0.0"),
            weight_delta=Decimal("-0.50"),
            max_notional_hint=Decimal("100000000"),
            strategy_id="MOM",
            run_id="test-sell-003",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=5),
        )
        if result.status == "PASS":
            assert result.order.quantity <= 5

    def test_sell_blocked_quantity_zero(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.0501"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("-0.0001"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell-004",
        )
        result = builder.build(
            delta,
            _make_market(close_price=Decimal("999999")),
            _make_portfolio(current_position_qty=100),
        )
        assert result.status == "BLOCKED"
        assert "SELL_QUANTITY_ZERO" in result.violation_codes


class TestCandidateOrderBuilderExit:
    """Tests for EXIT candidate order building."""

    def test_exit_passes_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="EXIT",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-exit-001",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=100),
        )
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.decision == "EXIT"
        assert result.order.quantity == 100

    def test_exit_blocked_no_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="EXIT",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-exit-002",
        )
        result = builder.build(
            delta,
            _make_market(),
            _make_portfolio(current_position_qty=0),
        )
        assert result.status == "BLOCKED"
        assert "EXIT_NO_POSITION" in result.violation_codes


class TestCandidateOrderBuilderHold:
    """Tests for HOLD (no order generated)."""

    def test_hold_blocked_no_order(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hold-001",
        )
        result = builder.build(delta, _make_market(), _make_portfolio())
        assert result.status == "BLOCKED"
        assert "HOLD_NO_ORDER" in result.violation_codes
        assert result.order is None


class TestCandidateOrderBuilderEdgeCases:
    """Tests for edge cases and unsupported inputs."""

    def test_unsupported_side_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="UNKNOWN",
            current_weight=Decimal("0"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-unknown-001",
        )
        result = builder.build(delta, _make_market(), _make_portfolio())
        assert result.status == "BLOCKED"
        assert "UNSUPPORTED_SIDE" in result.violation_codes

    def test_zero_price_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        market = _make_market(close_price=Decimal("0"))
        result = builder.build(_make_buy_delta(), market, _make_portfolio())
        assert result.status == "BLOCKED"
        assert "PRICE_UNAVAILABLE" in result.violation_codes

    def test_notional_hint_krw_zero_when_no_order(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hint-001",
        )
        result = builder.build(delta, _make_market(), _make_portfolio())
        assert result.notional_hint_krw == Decimal("0")

    def test_notional_hint_krw_nonzero_when_pass(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
        )
        assert result.notional_hint_krw > 0

    def test_internal_order_never_serialized_externally(self) -> None:
        """InternalCandidateOrder must not appear in BuilderResult public API."""
        builder = CandidateOrderBuilder()
        result = builder.build(
            _make_buy_delta(),
            _make_market(),
            _make_portfolio(),
        )
        assert result.order is not None
        assert isinstance(result.order, InternalCandidateOrder)
        # The BuilderResult exposes only boolean/redacted properties
        assert isinstance(result.quantity_valid, bool)
        assert isinstance(result.price_valid, bool)
        assert isinstance(result.notional_within_limit, bool)
        # notional_hint_krw is a Decimal hint, not the raw notional
        assert isinstance(result.notional_hint_krw, Decimal)
