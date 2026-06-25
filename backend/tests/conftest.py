"""Pytest configuration for backend tests."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch):
    """Remove trading configuration env variables to prevent test interference."""
    for var in (
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL",
        "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS",
        "LOG_LEVEL", "TZ", "LIVE_AUTO_ENABLED", "KIS_REAL_ORDER_ENABLED",
        "KIS_REAL_READ_ONLY_ENABLED",
    ):
        monkeypatch.delenv(var, raising=False)


from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from copy import deepcopy

from backend.portfolio.fixture_loader import (
    PortfolioStateProviderResult,
    load_portfolio_state_fixture,
)
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision
from backend.trading.trade_intent_builder import TradeIntentDeltaBuilder

FIXTURES = Path(__file__).resolve().parent.parent.parent / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
FINGERPRINT = "c" * 64


@pytest.fixture
def build_trade_intent_context():
    def _build():
        target = p5f_target_snapshot()
        bridge_result = validate_ai_decision_against_target(
            valid_bridge_decision(target),
            target,
        )
        payload = deepcopy(load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json").payload)
        state = PortfolioStateBuilder().build(
            provider_result=PortfolioStateProviderResult(
                payload=payload,
                input_fingerprint=FINGERPRINT,
                network_calls=0,
            ),
            as_of_date=AS_OF,
            now=FIXED_NOW,
        )
        snapshot = TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            now=FIXED_NOW,
        )
        return target, bridge_result, state, snapshot
    return _build


@pytest.fixture
def build_trade_intent_snapshot(build_trade_intent_context):
    def _build():
        _, _, _, snapshot = build_trade_intent_context()
        return snapshot
    return _build


@pytest.fixture
def p5i_market_input():
    from backend.trading.candidate_order_preflight_models import CandidateOrderPreflightMarketInput
    from decimal import Decimal
    def _make(**overrides):
        defaults = {
            "symbol": "005930",
            "close_price_krw": Decimal("70000"),
            "avg_trading_value_20d_krw": Decimal("10000000000"),
            "bid_ask_spread_pct": Decimal("0.001"),
            "volatility_20d": Decimal("0.01"),
            "market_regime": "risk_on",
        }
        defaults.update(overrides)
        return CandidateOrderPreflightMarketInput(**defaults)
    return _make


@pytest.fixture
def build_candidate_order_preflight_context(build_trade_intent_context, p5i_market_input):
    from backend.trading.candidate_order_preflight import CandidateOrderRiskPreflightBuilder
    def _build(builder=None, market_input=None, trading_mode="dry_run", now=None):
        target, bridge_result, state, trade_intent = build_trade_intent_context()
        if market_input is None:
            market_input = p5i_market_input()
        if builder is None:
            builder = CandidateOrderRiskPreflightBuilder()
        snapshot = builder.build(
            trade_intent=trade_intent,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            market_input=market_input,
            trading_mode=trading_mode,
            now=now or FIXED_NOW,
        )
        return target, bridge_result, state, trade_intent, snapshot
    return _build
