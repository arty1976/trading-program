"""Tests for P5H Trade Intent Delta computation.

Covers:
- BUY/SELL/HOLD delta computation from portfolio state vs AI Decision target weights
- Fail-closed NO_TRADE on: FAIL portfolio state, negative positions, broken lineage, empty targets
- SELL quantity capping by held position quantity
- Delta model validation constraints
- No network calls; all timestamps are Asia/Seoul timezone-aware
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.execution.intent.delta import TradeIntentDeltaComputer
from backend.execution.intent.models import (
    TargetWeightInput,
    TradeIntentDeltaItem,
    TradeIntentDeltaResult,
    TradeIntentDeltaStatus,
    TradeIntentSide,
)
from backend.execution.portfolio.models import (
    PortfolioCash,
    PortfolioPosition,
    PortfolioState,
    PortfolioStateLineage,
    PortfolioStateStatus,
)


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2024, 6, 15)


def _make_lineage() -> PortfolioStateLineage:
    return PortfolioStateLineage(
        ai_decision_id="ai-dec-001",
        ai_decision_symbol="005930",
        ai_decision_timestamp=datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST),
        ai_decision_confidence=0.85,
        ai_decision_type="BUY",
        source="fixture",
    )


def _make_cash(
    available: str = "50000000",
    equity: str = "100000000",
    weight: str = "0.50",
) -> PortfolioCash:
    return PortfolioCash(
        available_cash=Decimal(available),
        total_equity=Decimal(equity),
        cash_weight=Decimal(weight),
    )


def _make_position(
    symbol: str = "005930",
    quantity: int = 100,
    avg_price: str = "70000",
    current_price: str = "70000",
    current_weight: str = "0.07",
) -> PortfolioPosition:
    return PortfolioPosition(
        symbol=symbol,
        quantity=quantity,
        avg_price=Decimal(avg_price),
        current_price=Decimal(current_price),
        current_weight=Decimal(current_weight),
    )


def _make_state(
    *,
    positions: list[PortfolioPosition] | None = None,
    cash: PortfolioCash | None = None,
    lineage: PortfolioStateLineage | None = None,
    status: PortfolioStateStatus = PortfolioStateStatus.PASS,
    errors: list[str] | None = None,
) -> PortfolioState:
    return PortfolioState(
        as_of_date=AS_OF_DATE,
        state_timestamp=datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST),
        status=status,
        positions=positions if positions is not None else [_make_position()],
        cash=cash or _make_cash(),
        lineage=lineage or _make_lineage(),
        errors=errors or [],
    )


def _make_target(
    symbol: str = "005930",
    target_weight: str = "0.10",
    decision: str = "BUY",
    decision_id: str = "ai-dec-001",
    current_price: str = "70000",
) -> TargetWeightInput:
    return TargetWeightInput(
        symbol=symbol,
        target_weight=Decimal(target_weight),
        decision=decision,
        decision_id=decision_id,
        current_price=Decimal(current_price),
    )


class TestTradeIntentDeltaComputer:
    """Tests for TradeIntentDeltaComputer."""

    def test_buy_delta_computed(self) -> None:
        state = _make_state()
        target = _make_target(target_weight="0.10")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        assert len(result.deltas) == 1
        delta = result.deltas[0]
        assert delta.side is TradeIntentSide.BUY
        assert delta.quantity > 0
        assert delta.target_weight == Decimal("0.10")
        assert delta.current_weight == Decimal("0.07")
        assert delta.weight_delta > 0

    def test_sell_delta_computed(self) -> None:
        state = _make_state(
            positions=[_make_position(current_weight="0.10", quantity=200)]
        )
        target = _make_target(target_weight="0.05", decision="SELL")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        assert len(result.deltas) == 1
        delta = result.deltas[0]
        assert delta.side is TradeIntentSide.SELL
        assert delta.quantity > 0
        assert delta.weight_delta < 0

    def test_sell_capped_by_position_quantity(self) -> None:
        state = _make_state(
            positions=[_make_position(quantity=5, current_weight="0.10")]
        )
        target = _make_target(target_weight="0.0", decision="EXIT")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        delta = result.deltas[0]
        assert delta.side is TradeIntentSide.SELL
        assert delta.quantity <= 5

    def test_sell_without_position_skipped(self) -> None:
        state = _make_state(positions=[])
        target = _make_target(target_weight="0.0", decision="SELL")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_hold_delta_below_threshold(self) -> None:
        state = _make_state(
            positions=[_make_position(current_weight="0.0700")]
        )
        target = _make_target(target_weight="0.0701")
        computer = TradeIntentDeltaComputer(min_delta_weight=Decimal("0.001"))
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_fail_closed_on_fail_portfolio_state(self) -> None:
        state = _make_state(
            status=PortfolioStateStatus.FAIL,
            errors=["some error"],
        )
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert "FAIL" in result.reason

    def test_fail_closed_on_negative_position(self) -> None:
        state = _make_state()
        state.positions[0].quantity = -10
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert "Negative position" in result.reason

    def test_fail_closed_on_broken_lineage_missing_id(self) -> None:
        lineage = _make_lineage()
        lineage.ai_decision_id = ""
        state = _make_state(lineage=lineage)
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert "lineage" in result.reason.lower() or "Broken" in result.reason

    def test_fail_closed_on_broken_lineage_missing_symbol(self) -> None:
        lineage = _make_lineage()
        lineage.ai_decision_symbol = ""
        state = _make_state(lineage=lineage)
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_fail_closed_on_broken_lineage_confidence_out_of_range(self) -> None:
        lineage = _make_lineage()
        lineage.ai_decision_confidence = -0.1
        state = _make_state(lineage=lineage)
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_fail_closed_on_broken_lineage_confidence_above_one(self) -> None:
        lineage = _make_lineage()
        lineage.ai_decision_confidence = 1.5
        state = _make_state(lineage=lineage)
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_fail_closed_on_broken_lineage_missing_type(self) -> None:
        lineage = _make_lineage()
        lineage.ai_decision_type = ""
        state = _make_state(lineage=lineage)
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_no_target_weights_produces_no_trade(self) -> None:
        state = _make_state()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert "No target weights" in result.reason

    def test_all_hold_produces_no_trade(self) -> None:
        state = _make_state(
            positions=[_make_position(current_weight="0.10")]
        )
        target = _make_target(target_weight="0.10")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_multiple_deltas(self) -> None:
        state = _make_state(
            positions=[
                _make_position(symbol="005930", current_weight="0.05"),
                _make_position(symbol="000660", current_weight="0.03"),
            ]
        )
        targets = [
            _make_target(symbol="005930", target_weight="0.10"),
            _make_target(symbol="000660", target_weight="0.08"),
        ]
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=targets,
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        assert len(result.deltas) == 2

    def test_lineage_in_result(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert "ai_decision_id" in result.lineage
        assert result.lineage["ai_decision_id"] == "ai-dec-001"
        assert result.lineage["ai_decision_symbol"] == "005930"
        assert result.lineage["ai_decision_type"] == "BUY"
        assert result.lineage["source"] == "fixture"

    def test_computed_at_is_timezone_aware(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
            now=datetime(2024, 6, 15, 12, 0, 0, tzinfo=KST),
        )
        assert result.computed_at.tzinfo is not None
        assert result.computed_at.utcoffset() is not None

    def test_buy_delta_notional_value(self) -> None:
        state = _make_state()
        target = _make_target(target_weight="0.10")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        delta = result.deltas[0]
        expected_notional = Decimal(delta.quantity) * delta.current_price
        assert delta.notional_value == expected_notional

    def test_new_symbol_buy_delta(self) -> None:
        state = _make_state(positions=[])
        target = _make_target(symbol="000660", target_weight="0.05")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        delta = result.deltas[0]
        assert delta.side is TradeIntentSide.BUY
        assert delta.current_weight == Decimal("0")
        assert delta.target_weight == Decimal("0.05")

    def test_zero_quantity_after_rounding_skipped(self) -> None:
        state = _make_state(
            positions=[_make_position(current_weight="0.07")],
            cash=_make_cash(equity="1000", available="500", weight="0.50"),
        )
        target = _make_target(target_weight="0.0701", current_price="999999")
        computer = TradeIntentDeltaComputer(min_delta_weight=Decimal("0.00001"))
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE

    def test_as_of_date_in_result(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.as_of_date == AS_OF_DATE.isoformat()

    def test_as_of_date_override(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        override = date(2024, 7, 1)
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
            as_of_date=override,
        )
        assert result.as_of_date == override.isoformat()

    def test_no_trade_result_has_reason(self) -> None:
        state = _make_state()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert result.reason is not None
        assert len(result.reason) > 0

    def test_no_trade_result_has_empty_deltas(self) -> None:
        state = _make_state()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[],
        )
        assert result.status is TradeIntentDeltaStatus.NO_TRADE
        assert len(result.deltas) == 0

    def test_trade_result_has_lineage_with_portfolio_date(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert "portfolio_as_of_date" in result.lineage
        assert result.lineage["portfolio_as_of_date"] == AS_OF_DATE.isoformat()

    def test_trade_result_has_ai_decision_confidence(self) -> None:
        state = _make_state()
        target = _make_target()
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert "ai_decision_confidence" in result.lineage
        assert result.lineage["ai_decision_confidence"] == 0.85

    def test_sell_delta_quantity_positive(self) -> None:
        state = _make_state(
            positions=[_make_position(current_weight="0.10", quantity=200)]
        )
        target = _make_target(target_weight="0.05", decision="SELL")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        delta = result.deltas[0]
        assert delta.quantity > 0
        assert delta.quantity <= 200

    def test_buy_delta_uses_total_equity(self) -> None:
        state = _make_state(
            cash=_make_cash(equity="200000000", available="100000000", weight="0.50")
        )
        target = _make_target(target_weight="0.10")
        computer = TradeIntentDeltaComputer()
        result = computer.compute(
            portfolio_state=state,
            target_weights=[target],
        )
        assert result.status is TradeIntentDeltaStatus.TRADE
        delta = result.deltas[0]
        assert delta.total_equity == Decimal("200000000")


class TestTradeIntentDeltaModels:
    """Tests for trade intent delta Pydantic models."""

    def test_buy_delta_item_valid(self) -> None:
        item = TradeIntentDeltaItem(
            symbol="005930",
            side=TradeIntentSide.BUY,
            quantity=10,
            target_weight=Decimal("0.10"),
            current_weight=Decimal("0.07"),
            weight_delta=Decimal("0.03"),
            current_price=Decimal("70000"),
            total_equity=Decimal("100000000"),
            notional_value=Decimal("700000"),
        )
        assert item.side is TradeIntentSide.BUY
        assert item.quantity == 10

    def test_sell_delta_item_valid(self) -> None:
        item = TradeIntentDeltaItem(
            symbol="005930",
            side=TradeIntentSide.SELL,
            quantity=5,
            target_weight=Decimal("0.05"),
            current_weight=Decimal("0.10"),
            weight_delta=Decimal("-0.05"),
            current_price=Decimal("70000"),
            total_equity=Decimal("100000000"),
            notional_value=Decimal("350000"),
        )
        assert item.side is TradeIntentSide.SELL

    def test_buy_with_negative_delta_rejected(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaItem(
                symbol="005930",
                side=TradeIntentSide.BUY,
                quantity=10,
                target_weight=Decimal("0.05"),
                current_weight=Decimal("0.10"),
                weight_delta=Decimal("-0.05"),
                current_price=Decimal("70000"),
                total_equity=Decimal("100000000"),
                notional_value=Decimal("700000"),
            )

    def test_sell_with_positive_delta_rejected(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaItem(
                symbol="005930",
                side=TradeIntentSide.SELL,
                quantity=5,
                target_weight=Decimal("0.10"),
                current_weight=Decimal("0.05"),
                weight_delta=Decimal("0.05"),
                current_price=Decimal("70000"),
                total_equity=Decimal("100000000"),
                notional_value=Decimal("350000"),
            )

    def test_trade_result_requires_deltas(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.TRADE,
                deltas=[],
                as_of_date="2024-06-15",
                computed_at=datetime(2024, 6, 15, 12, 0, 0, tzinfo=KST),
            )

    def test_no_trade_result_requires_reason(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                deltas=[],
                reason=None,
                as_of_date="2024-06-15",
                computed_at=datetime(2024, 6, 15, 12, 0, 0, tzinfo=KST),
            )

    def test_no_trade_result_cannot_have_deltas(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                deltas=[
                    TradeIntentDeltaItem(
                        symbol="005930",
                        side=TradeIntentSide.BUY,
                        quantity=10,
                        target_weight=Decimal("0.10"),
                        current_weight=Decimal("0.07"),
                        weight_delta=Decimal("0.03"),
                        current_price=Decimal("70000"),
                        total_equity=Decimal("100000000"),
                        notional_value=Decimal("700000"),
                    )
                ],
                reason="test",
                as_of_date="2024-06-15",
                computed_at=datetime(2024, 6, 15, 12, 0, 0, tzinfo=KST),
            )

    def test_computed_at_must_be_timezone_aware(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                deltas=[],
                reason="test",
                as_of_date="2024-06-15",
                computed_at=datetime(2024, 6, 15, 12, 0, 0),
            )

    def test_target_weight_input_valid(self) -> None:
        target = TargetWeightInput(
            symbol="005930",
            target_weight=Decimal("0.10"),
            decision="BUY",
            decision_id="ai-dec-001",
            current_price=Decimal("70000"),
        )
        assert target.symbol == "005930"
        assert target.target_weight == Decimal("0.10")

    def test_target_weight_input_rejects_bad_symbol(self) -> None:
        with pytest.raises(Exception):
            TargetWeightInput(
                symbol="abc",
                target_weight=Decimal("0.10"),
                decision="BUY",
                decision_id="ai-dec-001",
                current_price=Decimal("70000"),
            )

    def test_target_weight_input_rejects_negative_price(self) -> None:
        with pytest.raises(Exception):
            TargetWeightInput(
                symbol="005930",
                target_weight=Decimal("0.10"),
                decision="BUY",
                decision_id="ai-dec-001",
                current_price=Decimal("-1"),
            )

    def test_target_weight_input_rejects_weight_above_one(self) -> None:
        with pytest.raises(Exception):
            TargetWeightInput(
                symbol="005930",
                target_weight=Decimal("1.5"),
                decision="BUY",
                decision_id="ai-dec-001",
                current_price=Decimal("70000"),
            )

    def test_target_weight_input_rejects_negative_weight(self) -> None:
        with pytest.raises(Exception):
            TargetWeightInput(
                symbol="005930",
                target_weight=Decimal("-0.1"),
                decision="BUY",
                decision_id="ai-dec-001",
                current_price=Decimal("70000"),
            )

    def test_delta_item_weight_delta_must_match(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaItem(
                symbol="005930",
                side=TradeIntentSide.BUY,
                quantity=10,
                target_weight=Decimal("0.10"),
                current_weight=Decimal("0.07"),
                weight_delta=Decimal("0.05"),
                current_price=Decimal("70000"),
                total_equity=Decimal("100000000"),
                notional_value=Decimal("700000"),
            )

    def test_buy_side_requires_positive_quantity(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaItem(
                symbol="005930",
                side=TradeIntentSide.BUY,
                quantity=0,
                target_weight=Decimal("0.10"),
                current_weight=Decimal("0.07"),
                weight_delta=Decimal("0.03"),
                current_price=Decimal("70000"),
                total_equity=Decimal("100000000"),
                notional_value=Decimal("0"),
            )

    def test_sell_side_requires_positive_quantity(self) -> None:
        with pytest.raises(Exception):
            TradeIntentDeltaItem(
                symbol="005930",
                side=TradeIntentSide.SELL,
                quantity=0,
                target_weight=Decimal("0.05"),
                current_weight=Decimal("0.10"),
                weight_delta=Decimal("-0.05"),
                current_price=Decimal("70000"),
                total_equity=Decimal("100000000"),
                notional_value=Decimal("0"),
            )
