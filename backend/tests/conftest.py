from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision
from backend.trading.candidate_order_preflight import (
    CandidateOrderRiskPreflightBuilder,
)
from backend.trading.candidate_order_preflight_models import (
    CandidateOrderPreflightMarketInput,
)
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


@pytest.fixture
def p5i_market_input():
    def _build(**overrides):
        payload = {
            "symbol": "005930",
            "close_price_krw": "71000",
            "avg_trading_value_20d_krw": "884000000000",
            "bid_ask_spread_pct": "0.001",
            "volatility_20d": "0.01",
            "market_regime": "risk_on",
        }
        payload.update(overrides)
        return CandidateOrderPreflightMarketInput.model_validate(payload)

    return _build


@pytest.fixture
def build_candidate_order_preflight_context(
    build_trade_intent_context,
    p5i_market_input,
):
    def _build(**overrides):
        target, bridge_result, state, trade_intent = build_trade_intent_context()
        builder = overrides.pop("builder", CandidateOrderRiskPreflightBuilder())
        snapshot = builder.build(
            trade_intent=trade_intent,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            market_input=overrides.pop("market_input", p5i_market_input()),
            trading_mode=overrides.pop("trading_mode", "dry_run"),
            now=P5H_FIXED_NOW,
            **overrides,
        )
        return target, bridge_result, state, trade_intent, snapshot

    return _build
