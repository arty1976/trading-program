from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.portfolio.fixture_loader import (
    PortfolioStateProviderResult,
    load_portfolio_state_fixture,
)
from backend.portfolio.models import PortfolioStateReasonCode
from backend.portfolio.state_builder import PortfolioStateBuildError, PortfolioStateBuilder


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
FINGERPRINT = "a" * 64


def _payload():
    return deepcopy(load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json").payload)


def _result(payload, *, network_calls=0):
    return PortfolioStateProviderResult(
        payload=payload,
        input_fingerprint=FINGERPRINT,
        network_calls=network_calls,
    )


def _build(payload, *, network_calls=0):
    return PortfolioStateBuilder().build(
        provider_result=_result(payload, network_calls=network_calls),
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def test_builder_builds_pass_state_from_fixture():
    snapshot = PortfolioStateBuilder().build(
        provider_result=load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json"),
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )
    assert snapshot.manifest.network_calls == 0
    assert snapshot.manifest.position_count == 1
    assert snapshot.manifest.pending_order_count == 0


def test_negative_cash_blocks_state_build():
    invalid = load_portfolio_state_fixture(FIXTURES / "portfolio_state_invalid.json")
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.CASH_NEGATIVE.value):
        PortfolioStateBuilder().build(provider_result=invalid, as_of_date=AS_OF, now=FIXED_NOW)


def test_stale_state_blocks_state_build():
    payload = _payload()
    payload["state_timestamp"] = "2026-06-22T15:00:00+09:00"
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.STATE_INPUT_STALE.value):
        _build(payload)


def test_invalid_position_blocks_state_build():
    payload = _payload()
    payload["positions"][0]["current_weight"] = "0.20"
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.POSITION_INVALID.value):
        _build(payload)


def test_pending_order_conflict_blocks_state_build():
    payload = _payload()
    pending = {
        "client_intent_ref": "intent-1",
        "symbol": "005930",
        "side": "BUY",
        "remaining_shares": 1,
        "target_weight_delta": "0.01",
        "status": "PENDING",
        "created_at": "2026-06-22T16:25:00+09:00",
        "valid_until": "2026-06-22T16:55:00+09:00",
    }
    payload["pending_orders"] = [
        pending,
        {**pending, "client_intent_ref": "intent-2"},
    ]
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.PENDING_CONFLICT.value):
        _build(payload)


def test_daily_usage_limit_blocks_state_build():
    payload = _payload()
    payload["daily_usage"]["used_order_count"] = 11
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value):
        _build(payload)


def test_exposure_limit_blocks_state_build():
    payload = _payload()
    payload["exposures"]["sector_weights"]["KOSPI"] = "0.31"
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value):
        _build(payload)


def test_network_calls_block_state_build():
    payload = _payload()
    with pytest.raises(PortfolioStateBuildError, match=PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value):
        _build(payload, network_calls=1)
