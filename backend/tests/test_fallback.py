import pytest
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.ai.fallback import (
    FallbackRuleEngine,
    FallbackInput,
    FallbackDecision,
    TradeAction,
    fallback_engine,
)

KST = ZoneInfo("Asia/Seoul")


@pytest.fixture
def engine():
    return FallbackRuleEngine()


def test_buy_restricted(engine):
    inp = FallbackInput(
        symbol="005930",
        current_position_qty=0,
        proposed_action=TradeAction.BUY,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is False
    assert decision.action == TradeAction.NO_TRADE
    assert "restricted" in decision.reason.lower() or "buy" in decision.reason.lower()


def test_sell_allowed_with_position(engine):
    inp = FallbackInput(
        symbol="005930",
        current_position_qty=100,
        proposed_action=TradeAction.SELL,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is True
    assert decision.action == TradeAction.SELL
    assert "liquidation" in decision.reason.lower()


def test_sell_risk_reduction(engine):
    inp = FallbackInput(
        symbol="005930",
        current_position_qty=50,
        proposed_action=TradeAction.SELL,
        is_risk_reduction=True,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is True
    assert decision.action == TradeAction.SELL
    assert "risk-reduction" in decision.reason.lower()


def test_sell_rejected_no_position(engine):
    inp = FallbackInput(
        symbol="005930",
        current_position_qty=0,
        proposed_action=TradeAction.SELL,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is False
    assert decision.action == TradeAction.NO_TRADE


def test_cancel_allowed(engine):
    inp = FallbackInput(
        symbol="005930",
        proposed_action=TradeAction.CANCEL,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is True
    assert decision.action == TradeAction.CANCEL


def test_hold_defaults_to_no_trade(engine):
    inp = FallbackInput(
        symbol="005930",
        proposed_action=TradeAction.HOLD,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is True
    assert decision.action == TradeAction.NO_TRADE


def test_none_defaults_to_no_trade(engine):
    inp = FallbackInput(
        symbol="005930",
        proposed_action=None,
    )
    decision = engine.evaluate(inp)
    assert decision.allowed is True
    assert decision.action == TradeAction.NO_TRADE


def test_dict_input(engine):
    decision = engine.evaluate({
        "symbol": "005930",
        "current_position_qty": 10,
        "proposed_action": "SELL",
    })
    assert decision.allowed is True
    assert decision.action == TradeAction.SELL


def test_timezone_awareness():
    naive_dt = datetime(2024, 1, 1, 12, 0, 0)
    inp = FallbackInput(
        symbol="005930",
        timestamp=naive_dt,
    )
    assert inp.timestamp.tzinfo is not None
    assert inp.timestamp.tzinfo == KST


def test_singleton_instance():
    assert fallback_engine is not None
    assert isinstance(fallback_engine, FallbackRuleEngine)
