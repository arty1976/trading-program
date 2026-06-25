from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision
from backend.trading.trade_intent_builder import TradeIntentDeltaBuilder


P5G_PORTFOLIO_FIXTURES = (
    Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
)
P5H_AS_OF = date(2026, 6, 22)
P5H_KST = ZoneInfo("Asia/Seoul")
P5H_FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=P5H_KST)


@pytest.fixture
def build_trade_intent_context():
    def _build():
        target = p5f_target_snapshot()
        bridge_result = validate_ai_decision_against_target(
            valid_bridge_decision(target),
            target,
        )
        state = PortfolioStateBuilder().build(
            provider_result=load_portfolio_state_fixture(
                P5G_PORTFOLIO_FIXTURES / "portfolio_state_pass.json"
            ),
            as_of_date=P5H_AS_OF,
            now=P5H_FIXED_NOW,
        )
        snapshot = TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            now=P5H_FIXED_NOW,
        )
        return target, bridge_result, state, snapshot

    return _build


@pytest.fixture
def build_trade_intent_snapshot(build_trade_intent_context):
    def _build():
        return build_trade_intent_context()[3]

    return _build
