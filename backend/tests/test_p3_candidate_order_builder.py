"""P3-05: CandidateOrderBuilder & OrderIntent unit tests.

Tests BUY/SELL/REDUCE/EXIT quantity calculation, KRX tick-size rounding,
HOLD blocking, limit caps, live mode price blocking, and OrderIntent model.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validator import AIDecisionPayload
from backend.config import Settings
from backend.orders.candidate_builder import CandidateOrderBuilder
from backend.orders.order_intent import CandidateOrderResult, OrderIntent
from backend.orders.tick_size import krx_tick_size, round_to_tick
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 19, 9, 0, tzinfo=KST)


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "_env_file": None,
        "MAX_SINGLE_ORDER_VALUE_KRW": 2_000_000.0,
        "MAX_LIQUIDITY_PARTICIPATION_RATE": 0.005,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _decision(**overrides: Any) -> AIDecisionPayload:
    base: dict[str, Any] = {
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.85,
        "target_weight": 0.05,
        "max_order_value": 1_000_000,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
    }
    base.update(overrides)
    return AIDecisionPayload(**base)


def _context(
    mode: str = TradingMode.DRY_RUN,
    total_equity: float = 10_000_000.0,
    cash: float = 5_000_000.0,
    close_price: float = 70_000.0,
    current_positions: dict | None = None,
    current_symbol_weight: float = 0.0,
    avg_trading_value_20d: float = 1_000_000_000.0,
) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 19),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-19",
            "open_price": close_price,
            "high_price": close_price + 1_000,
            "low_price": close_price - 1_000,
            "close_price": close_price,
            "volume": 1_000_000,
            "prev_close_price": close_price,
        },
        portfolio_snapshot={
            "total_equity": total_equity,
            "cash": cash,
            "current_symbol_weight": current_symbol_weight,
            "daily_pnl": 0.0,
            "monthly_pnl": 0.0,
            "max_drawdown": 0.0,
            "pending_orders": [],
            "current_positions": current_positions or {},
        },
        account_snapshot={},
        market_snapshot={
            "avg_trading_value_20d": avg_trading_value_20d,
            "bid_ask_spread_pct": 0.001,
            "volatility_20d": 0.01,
            "is_market_open": True,
            "market_regime": "risk_on",
        },
        source="KRX",
        run_id="run-p3-05",
        strategy_id="strategy-p3-05",
    )


# ── KRX Tick Size Tests ──────────────────────────────────────────

def test_krx_tick_size_bands():
    assert krx_tick_size(500) == 1
    assert krx_tick_size(999) == 1
    assert krx_tick_size(1_000) == 5
    assert krx_tick_size(4_999) == 5
    assert krx_tick_size(5_000) == 10
    assert krx_tick_size(9_999) == 10
    assert krx_tick_size(10_000) == 50
    assert krx_tick_size(49_999) == 50
    assert krx_tick_size(50_000) == 100
    assert krx_tick_size(99_999) == 100
    assert krx_tick_size(100_000) == 500
    assert krx_tick_size(499_999) == 500
    assert krx_tick_size(500_000) == 1_000
    assert krx_tick_size(1_000_000) == 1_000


def test_krx_tick_size_invalid():
    with pytest.raises(ValueError):
        krx_tick_size(0)
    with pytest.raises(ValueError):
        krx_tick_size(-1)


def test_round_to_tick_buy_rounds_up():
    # 70,025 in the 50,000-100,000 band (tick=100) → ceil to 70,100
    assert round_to_tick(70_025.0, "BUY") == 70_100


def test_round_to_tick_sell_rounds_down():
    # 70,025 in the 50,000-100,000 band (tick=100) → floor to 70,000
    assert round_to_tick(70_025.0, "SELL") == 70_000


def test_round_to_tick_exact_price():
    assert round_to_tick(70_000.0, "BUY") == 70_000
    assert round_to_tick(70_000.0, "SELL") == 70_000


def test_round_to_tick_invalid_side():
    with pytest.raises(ValueError, match="side"):
        round_to_tick(70_000.0, "HOLD")


# ── BUY Tests ────────────────────────────────────────────────────

def test_buy_target_weight_quantity():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(target_weight=0.05, max_order_value=2_000_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    assert result.order_intent is not None
    intent = result.order_intent
    assert intent.side == "BUY"
    assert intent.decision == "BUY"
    # target_weight * equity = 0.05 * 10M = 500,000
    # price = round_to_tick(70000, "BUY") = 70,000
    # qty = 500,000 // 70,000 = 7
    assert intent.quantity == 7
    assert intent.price == 70_000
    assert intent.notional_value == 7 * 70_000
    assert intent.order_value == intent.notional_value


def test_buy_max_order_value_caps():
    builder = CandidateOrderBuilder(settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=10_000_000))
    # AI max_order_value is 300,000 — lower than target_weight * equity
    decision = _decision(target_weight=0.10, max_order_value=300_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    # Capped at 300,000 → qty = 300,000 // 70,000 = 4
    assert intent.quantity == 4
    assert "MAX_ORDER_VALUE_CAPPED" in intent.warnings


def test_buy_settings_max_single_order_caps():
    builder = CandidateOrderBuilder(settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=200_000))
    decision = _decision(target_weight=0.10, max_order_value=5_000_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    # Capped at 200,000 → qty = 200,000 // 70,000 = 2
    assert intent.quantity == 2
    assert "MAX_SINGLE_ORDER_VALUE_CAPPED" in intent.warnings


def test_buy_cash_insufficient():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(target_weight=0.05)
    ctx = _context(total_equity=10_000_000, cash=0, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "INSUFFICIENT_CASH" in result.violation_codes


def test_buy_cash_limit_caps_quantity():
    builder = CandidateOrderBuilder(settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=10_000_000))
    decision = _decision(target_weight=0.10, max_order_value=5_000_000)
    # Only 100,000 cash available
    ctx = _context(total_equity=10_000_000, cash=100_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.quantity == 1  # 100,000 // 70,000 = 1
    assert "CASH_LIMIT_CAPPED" in intent.warnings


def test_buy_liquidity_limit_caps():
    builder = CandidateOrderBuilder(
        settings=_settings(
            MAX_SINGLE_ORDER_VALUE_KRW=10_000_000,
            MAX_LIQUIDITY_PARTICIPATION_RATE=0.001,
        )
    )
    decision = _decision(target_weight=0.10, max_order_value=5_000_000)
    # avg_trading_value_20d=100_000_000 → liquidity cap = 100,000
    ctx = _context(
        total_equity=10_000_000,
        cash=5_000_000,
        close_price=70_000,
        avg_trading_value_20d=100_000_000,
    )

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.quantity == 1  # 100,000 // 70,000 = 1
    assert "LIQUIDITY_LIMIT_CAPPED" in intent.warnings


def test_buy_quantity_zero_blocked():
    builder = CandidateOrderBuilder(settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=10_000))
    decision = _decision(target_weight=0.001, max_order_value=10_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "BUY_QUANTITY_ZERO" in result.violation_codes


# RI-4: post-tick rounding re-verification
def test_buy_post_tick_rounding_reduces_quantity():
    """Tick rounding causes price to increase, potentially pushing notional
    above the limit. The builder must re-verify and reduce quantity."""
    builder = CandidateOrderBuilder(
        settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=10_000_000)
    )
    # max_order_value = 150,000
    # price_raw = 70_025 → rounds to 70,100 (BUY, tick=100 in 50k-100k band)
    # initial qty from buy_value: 150,000 // 70,100 = 2
    # notional = 2 * 70,100 = 140,200 ≤ 150,000 → OK
    decision = _decision(target_weight=0.015, max_order_value=150_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_025)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.price == 70_100
    assert intent.notional_value <= 150_000


# ── SELL Tests ───────────────────────────────────────────────────

def test_sell_weight_reduction():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="SELL", target_weight=0.02, confidence=0.85)
    ctx = _context(
        total_equity=10_000_000,
        cash=5_000_000,
        close_price=70_000,
        current_positions={"005930": {"quantity": 100}},
        current_symbol_weight=0.10,
    )

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.side == "SELL"
    assert intent.decision == "SELL"
    # excess = 0.10 - 0.02 = 0.08 → sell_value = 800,000
    # price = round_to_tick(70000, "SELL") = 70,000
    # qty = min(800,000 // 70,000, 100) = min(11, 100) = 11
    assert intent.quantity == 11
    assert intent.price == 70_000


def test_sell_no_position():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="SELL", target_weight=0.02)
    ctx = _context(current_positions={})

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "SELL_NO_POSITION" in result.violation_codes


# RI-5: target_weight >= current_weight → BLOCKED
def test_sell_target_weight_not_below_current():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="SELL", target_weight=0.10)
    ctx = _context(
        current_positions={"005930": {"quantity": 100}},
        current_symbol_weight=0.08,
    )

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "TARGET_WEIGHT_NOT_BELOW_CURRENT" in result.violation_codes


# ── REDUCE Tests ─────────────────────────────────────────────────

def test_reduce_same_as_sell():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="REDUCE", target_weight=0.03)
    ctx = _context(
        total_equity=10_000_000,
        cash=5_000_000,
        close_price=70_000,
        current_positions={"005930": {"quantity": 50}},
        current_symbol_weight=0.07,
    )

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.side == "SELL"
    assert intent.decision == "REDUCE"
    # excess = 0.07 - 0.03 = 0.04 → sell_value = 400,000
    # qty = min(400,000 // 70,000, 50) = min(5, 50) = 5
    assert intent.quantity == 5


# ── EXIT Tests ───────────────────────────────────────────────────

def test_exit_full_liquidation():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="EXIT", target_weight=0.0)
    ctx = _context(
        close_price=70_000,
        current_positions={"005930": {"quantity": 100}},
        current_symbol_weight=0.10,
    )

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.side == "SELL"
    assert intent.decision == "EXIT"
    assert intent.quantity == 100
    assert intent.order_reason == "EXIT: full position liquidation"


def test_exit_no_position():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="EXIT", target_weight=0.0)
    ctx = _context(current_positions={})

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "EXIT_NO_POSITION" in result.violation_codes


# ── HOLD Tests ───────────────────────────────────────────────────

def test_hold_blocked():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(decision="HOLD")
    ctx = _context()

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "HOLD_NO_ORDER" in result.violation_codes


# ── RI-3: Live Mode Price Source Tests ───────────────────────────

@pytest.mark.parametrize("mode", [TradingMode.LIVE_APPROVAL, TradingMode.LIVE_AUTO])
def test_live_mode_blocks_close_price_only(mode):
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision()
    ctx = _context(mode=mode)

    result = builder.build(ctx, decision)

    assert result.status == "BLOCKED"
    assert "LIVE_PRICE_SOURCE_MISSING" in result.violation_codes


# ── OrderIntent Model Tests ──────────────────────────────────────

def test_order_intent_to_candidate_order_dict():
    intent = OrderIntent(
        symbol="005930",
        side="BUY",
        decision="BUY",
        quantity=10,
        price=70_000,
        notional_value=700_000,
        order_value=700_000,
        target_weight=0.05,
        max_order_value=1_000_000,
        order_reason="test",
        run_id="run-1",
        strategy_id="strat-1",
        warnings=["TEST_WARNING"],
    )

    d = intent.to_candidate_order_dict()

    assert d["symbol"] == "005930"
    assert d["side"] == "BUY"
    assert d["quantity"] == 10
    assert d["price"] == 70_000
    assert d["order_value"] == 700_000
    assert d["order_type"] == "LIMIT"
    assert d["target_weight"] == 0.05
    assert d["warnings"] == ["TEST_WARNING"]


def test_order_intent_notional_consistency():
    builder = CandidateOrderBuilder(settings=_settings())
    decision = _decision(target_weight=0.05, max_order_value=1_000_000)
    ctx = _context(total_equity=10_000_000, cash=5_000_000, close_price=70_000)

    result = builder.build(ctx, decision)

    assert result.status == "PASS"
    intent = result.order_intent
    assert intent.notional_value == intent.quantity * intent.price
    assert intent.order_value == intent.notional_value
