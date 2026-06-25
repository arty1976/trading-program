from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.portfolio.fixture_loader import (
    PortfolioStateProviderResult,
    load_portfolio_state_fixture,
)
from backend.portfolio.models import PortfolioStateReasonCode
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.portfolio.state_contracts import (
    PortfolioStateUnusableError,
    assert_portfolio_state_compatible_with_bridge_result,
    assert_portfolio_state_compatible_with_target_snapshot,
)
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
FINGERPRINT = "b" * 64


def _payload():
    return deepcopy(load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json").payload)


def _state(payload=None):
    payload = payload or _payload()
    return PortfolioStateBuilder().build(
        provider_result=PortfolioStateProviderResult(
            payload=payload,
            input_fingerprint=FINGERPRINT,
            network_calls=0,
        ),
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def test_portfolio_state_is_compatible_with_p5e_target_snapshot():
    assert_portfolio_state_compatible_with_target_snapshot(
        state=_state(),
        target=p5f_target_snapshot(),
    )


def test_pending_order_conflict_blocks_p5e_target_snapshot():
    payload = _payload()
    payload["pending_orders"] = [
        {
            "client_intent_ref": "intent-005930",
            "symbol": "005930",
            "side": "BUY",
            "remaining_shares": 1,
            "target_weight_delta": "0.01",
            "status": "PENDING",
            "created_at": "2026-06-22T16:25:00+09:00",
            "valid_until": "2026-06-22T16:55:00+09:00",
        }
    ]
    with pytest.raises(PortfolioStateUnusableError, match=PortfolioStateReasonCode.PENDING_CONFLICT.value):
        assert_portfolio_state_compatible_with_target_snapshot(
            state=_state(payload),
            target=p5f_target_snapshot(),
        )


def test_daily_usage_at_limit_blocks_new_buy_target():
    payload = _payload()
    payload["daily_usage"]["used_order_count"] = 10
    with pytest.raises(PortfolioStateUnusableError, match=PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value):
        assert_portfolio_state_compatible_with_target_snapshot(
            state=_state(payload),
            target=p5f_target_snapshot(),
        )


def test_sector_exposure_projection_blocks_target_snapshot():
    payload = _payload()
    payload["exposures"]["sector_weights"]["KOSPI"] = "0.20"
    with pytest.raises(PortfolioStateUnusableError, match=PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value):
        assert_portfolio_state_compatible_with_target_snapshot(
            state=_state(payload),
            target=p5f_target_snapshot(),
        )


def test_cash_insufficient_blocks_target_snapshot():
    payload = _payload()
    payload["cash"]["available_cash_krw"] = "20000000"
    payload["cash"]["settled_cash_krw"] = "20000000"
    payload["cash"]["total_cash_krw"] = "20000000"
    payload["cash"]["cash_weight"] = "0.20"
    with pytest.raises(PortfolioStateUnusableError, match=PortfolioStateReasonCode.CASH_INSUFFICIENT.value):
        assert_portfolio_state_compatible_with_target_snapshot(
            state=_state(payload),
            target=p5f_target_snapshot(),
        )


def test_portfolio_state_is_compatible_with_pass_p5f_bridge_result():
    target = p5f_target_snapshot()
    bridge_result = validate_ai_decision_against_target(valid_bridge_decision(target), target)
    assert_portfolio_state_compatible_with_bridge_result(
        state=_state(),
        bridge_result=bridge_result,
    )


def test_failed_bridge_result_blocks_portfolio_state_gate():
    target = p5f_target_snapshot()
    payload = valid_bridge_decision(target)
    payload["target_weight"] = 0.1501
    bridge_result = validate_ai_decision_against_target(payload, target)
    with pytest.raises(PortfolioStateUnusableError, match=PortfolioStateReasonCode.AI_BRIDGE_NOT_PASS.value):
        assert_portfolio_state_compatible_with_bridge_result(
            state=_state(),
            bridge_result=bridge_result,
        )
