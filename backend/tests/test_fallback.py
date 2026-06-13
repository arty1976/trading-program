import pytest
from datetime import datetime
from zoneinfo import ZoneInfo
from pydantic import ValidationError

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

class TestFallbackRuleEngine:
    def test_buy_restricted(self, engine):
        inp = FallbackInput(
            symbol="005930",
            current_position_qty=0,
            proposed_action=TradeAction.BUY,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is False
        assert decision.action == TradeAction.NO_TRADE
        assert "restricted" in decision.reason.lower()

    def test_sell_no_position_rejected(self, engine):
        inp = FallbackInput(
            symbol="005930",
            current_position_qty=0,
            proposed_action=TradeAction.SELL,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is False
        assert decision.action == TradeAction.NO_TRADE
        assert "no existing position" in decision.reason.lower()

    def test_sell_liquidation_allowed(self, engine):
        inp = FallbackInput(
            symbol="005930",
            current_position_qty=100,
            proposed_action=TradeAction.SELL,
            is_risk_reduction=False,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is True
        assert decision.action == TradeAction.SELL
        assert "liquidation" in decision.reason.lower()

    def test_sell_risk_reduction_allowed(self, engine):
        inp = FallbackInput(
            symbol="005930",
            current_position_qty=100,
            proposed_action=TradeAction.SELL,
            is_risk_reduction=True,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is True
        assert decision.action == TradeAction.SELL
        assert "risk-reduction" in decision.reason.lower()

    def test_cancel_allowed(self, engine):
        inp = FallbackInput(
            symbol="005930",
            proposed_action=TradeAction.CANCEL,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is True
        assert decision.action == TradeAction.CANCEL

    def test_hold_defaults_to_no_trade(self, engine):
        inp = FallbackInput(
            symbol="005930",
            proposed_action=TradeAction.HOLD,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is True
        assert decision.action == TradeAction.NO_TRADE

    def test_none_action_defaults_to_no_trade(self, engine):
        inp = FallbackInput(
            symbol="005930",
            proposed_action=None,
        )
        decision = engine.evaluate(inp)
        assert decision.allowed is True
        assert decision.action == TradeAction.NO_TRADE

    def test_evaluate_with_dict_input(self, engine):
        data = {
            "symbol": "005930",
            "current_position_qty": 50,
            "proposed_action": "SELL",
            "is_risk_reduction": False,
        }
        decision = engine.evaluate(data)
        assert decision.allowed is True
        assert decision.action == TradeAction.SELL

class TestFallbackInputValidation:
    def test_negative_qty_rejected(self):
        with pytest.raises(ValidationError):
            FallbackInput(
                symbol="005930",
                current_position_qty=-1,
                proposed_action=TradeAction.SELL,
            )

    def test_empty_symbol_rejected(self):
        with pytest.raises(ValidationError):
            FallbackInput(
                symbol="",
                proposed_action=TradeAction.BUY,
            )

    def test_long_symbol_rejected(self):
        with pytest.raises(ValidationError):
            FallbackInput(
                symbol="A" * 11,
                proposed_action=TradeAction.BUY,
            )

    def test_naive_datetime_gets_kst(self):
        naive_dt = datetime(2024, 1, 1, 12, 0, 0)
        inp = FallbackInput(
            symbol="005930",
            timestamp=naive_dt,
        )
        assert inp.timestamp.tzinfo is not None
        assert inp.timestamp.tzinfo == KST

    def test_extra_fields_forbidden(self):
        with pytest.raises(ValidationError):
            FallbackInput(
                symbol="005930",
                proposed_action=TradeAction.BUY,
                unknown_field="test",
            )

def test_singleton_instance():
    assert fallback_engine is not None
    assert isinstance(fallback_engine, FallbackRuleEngine)
