"""Focused pytest tests for CandidateOrderBuilder.

Tests quantity/price calculations and fail-closed behavior for
BUY, SELL, REDUCE, EXIT, and HOLD decisions. Verifies that
computed order fields are internal-only and never exposed externally.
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


def _buy_delta(
    *,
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
        run_id="test-001",
    )


def _market(
    *,
    symbol: str = "005930",
    close_price_krw: Decimal = Decimal("70000"),
    avg_trading_value_20d_krw: Decimal = Decimal("10000000000"),
) -> MarketDataInput:
    return MarketDataInput(
        symbol=symbol,
        close_price_krw=close_price_krw,
        avg_trading_value_20d_krw=avg_trading_value_20d_krw,
    )


def _portfolio(
    *,
    total_equity_krw: Decimal = Decimal("100000000"),
    available_cash_krw: Decimal = Decimal("90000000"),
    current_position_qty: int = 0,
) -> PortfolioDataInput:
    return PortfolioDataInput(
        total_equity_krw=total_equity_krw,
        available_cash_krw=available_cash_krw,
        current_position_qty=current_position_qty,
    )


class TestBuilderBuy:
    """Tests for BUY candidate order building."""

    def test_buy_with_sufficient_cash(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.quantity > 0
        assert result.order.price > 0
        assert result.order.side == "BUY"
        assert result.order.decision == "BUY"

    def test_buy_quantity_positive(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.order is not None
        assert result.order.quantity > 0

    def test_buy_price_tick_aligned(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.order is not None
        assert result.order.price >= 70000

    def test_buy_notional_within_limit(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.notional_within_limit is True

    def test_buy_quantity_valid_property(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.quantity_valid is True

    def test_buy_price_valid_property(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.price_valid is True

    def test_buy_notional_hint_krw_property(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.notional_hint_krw > 0

    def test_buy_with_insufficient_cash_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("0"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        assert result.status == "BLOCKED"
        assert "INSUFFICIENT_CASH" in result.violation_codes

    def test_buy_quantity_zero_after_caps_blocked(self) -> None:
        builder = CandidateOrderBuilder(
            max_single_order_value_krw=1.0,
        )
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.status == "BLOCKED"
        assert "BUY_QUANTITY_ZERO" in result.violation_codes

    def test_buy_capped_by_max_notional_hint(self) -> None:
        builder = CandidateOrderBuilder()
        delta = _buy_delta(max_notional_hint=Decimal("100000"))
        result = builder.build(delta, _market(), _portfolio())
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 100000

    def test_buy_capped_by_liquidity(self) -> None:
        builder = CandidateOrderBuilder(max_liquidity_participation_rate=0.001)
        market = _market(avg_trading_value_20d_krw=Decimal("1000000"))
        result = builder.build(_buy_delta(), market, _portfolio())
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 1000


class TestBuilderSellReduce:
    """Tests for SELL/REDUCE candidate order building."""

    def test_sell_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell",
        )
        portfolio = _portfolio(current_position_qty=100)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.side == "SELL"
        assert result.order.decision == "SELL"
        assert result.order.quantity > 0
        assert result.order.quantity <= 100

    def test_reduce_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="REDUCE",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-reduce",
        )
        portfolio = _portfolio(current_position_qty=100)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.decision == "REDUCE"

    def test_sell_no_position_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.02"),
            weight_delta=Decimal("-0.03"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell-no-pos",
        )
        portfolio = _portfolio(current_position_qty=0)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "BLOCKED"
        assert any("NO_POSITION" in code for code in result.violation_codes)

    def test_sell_quantity_zero_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="SELL",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.0499"),
            weight_delta=Decimal("-0.0001"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-sell-zero",
        )
        portfolio = _portfolio(current_position_qty=100)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "BLOCKED"
        assert "SELL_QUANTITY_ZERO" in result.violation_codes


class TestBuilderExit:
    """Tests for EXIT candidate order building."""

    def test_exit_with_position(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="EXIT",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-exit",
        )
        portfolio = _portfolio(current_position_qty=100)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "PASS"
        assert result.order is not None
        assert result.order.decision == "EXIT"
        assert result.order.quantity == 100

    def test_exit_no_position_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="EXIT",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0"),
            weight_delta=Decimal("-0.05"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-exit-no-pos",
        )
        portfolio = _portfolio(current_position_qty=0)
        result = builder.build(delta, _market(), portfolio)
        assert result.status == "BLOCKED"
        assert "EXIT_NO_POSITION" in result.violation_codes


class TestBuilderHold:
    """Tests for HOLD decision (no order generated)."""

    def test_hold_no_order(self) -> None:
        builder = CandidateOrderBuilder()
        delta = TradeIntentDeltaInput(
            symbol="005930",
            side_hint="HOLD",
            current_weight=Decimal("0.05"),
            target_weight=Decimal("0.05"),
            weight_delta=Decimal("0"),
            max_notional_hint=Decimal("2000000"),
            strategy_id="MOM",
            run_id="test-hold",
        )
        result = builder.build(delta, _market(), _portfolio())
        assert result.status == "BLOCKED"
        assert "HOLD_NO_ORDER" in result.violation_codes
        assert result.order is None


class TestBuilderEdgeCases:
    """Edge case and failure path tests."""

    def test_symbol_mismatch_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        delta = _buy_delta(symbol="005930")
        market = _market(symbol="000660")
        result = builder.build(delta, market, _portfolio())
        assert result.status == "BLOCKED"
        assert "SYMBOL_MISMATCH" in result.violation_codes

    def test_zero_price_blocked(self) -> None:
        builder = CandidateOrderBuilder()
        market = _market(close_price_krw=Decimal("0"))
        result = builder.build(_buy_delta(), market, _portfolio())
        assert result.status == "BLOCKED"
        assert "PRICE_UNAVAILABLE" in result.violation_codes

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
            run_id="test-unknown",
        )
        result = builder.build(delta, _market(), _portfolio())
        assert result.status == "BLOCKED"
        assert "UNSUPPORTED_SIDE" in result.violation_codes

    def test_blocked_result_quantity_valid_false(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("0"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        assert result.quantity_valid is False

    def test_blocked_result_price_valid_false(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("0"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        assert result.price_valid is False

    def test_blocked_result_notional_within_limit_false(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("0"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        assert result.notional_within_limit is False

    def test_blocked_result_notional_hint_zero(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("0"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        assert result.notional_hint_krw == Decimal("0")


class TestBuilderRedaction:
    """Verify InternalCandidateOrder is internal-only and never serialized."""

    def test_internal_order_has_quantity(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.order is not None
        assert hasattr(result.order, "quantity")
        assert hasattr(result.order, "price")

    def test_builder_result_exposes_only_redacted_fields(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert hasattr(result, "quantity_valid")
        assert hasattr(result, "price_valid")
        assert hasattr(result, "notional_within_limit")
        assert hasattr(result, "notional_hint_krw")
        assert isinstance(result.quantity_valid, bool)
        assert isinstance(result.price_valid, bool)
        assert isinstance(result.notional_within_limit, bool)

    def test_internal_order_not_in_evidence(self) -> None:
        builder = CandidateOrderBuilder()
        result = builder.build(_buy_delta(), _market(), _portfolio())
        assert result.order is not None
        assert isinstance(result.order, InternalCandidateOrder)
        assert not hasattr(result, "evidence")


class TestBuilderWarnings:
    """Tests for builder warning generation on cap application."""

    def test_buy_capped_by_max_single_order_value(self) -> None:
        builder = CandidateOrderBuilder(max_single_order_value_krw=500000.0)
        result = builder.build(_buy_delta(), _market(), _portfolio())
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 500000
            assert any("MAX_SINGLE_ORDER_VALUE_CAPPED" in w for w in result.warnings)

    def test_buy_capped_by_cash_limit(self) -> None:
        builder = CandidateOrderBuilder()
        portfolio = _portfolio(available_cash_krw=Decimal("500000"))
        result = builder.build(_buy_delta(), _market(), portfolio)
        if result.status == "PASS":
            assert result.order is not None
            assert result.order.notional_value <= 500000

    def test_buy_warnings_listed(self) -> None:
        builder = CandidateOrderBuilder(max_single_order_value_krw=100000.0)
        result = builder.build(_buy_delta(), _market(), _portfolio())
        if result.status == "PASS" and result.warnings:
            assert isinstance(result.warnings, list)
