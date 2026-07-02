from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.backtest.models import (
    BacktestStatus,
    DailyBar,
    ExecutionPrice,
    RebalanceFrequency,
    assert_backtest_safe,
    backtest_config_fingerprint,
)
from backend.tests.p8h_fixtures import config, run


def test_config_is_typed_and_fingerprinted():
    value = config()
    assert value.rebalance_frequency is RebalanceFrequency.WEEKLY
    assert value.execution_price is ExecutionPrice.OPEN_NEXT
    assert len(backtest_config_fingerprint(value)) == 64


@pytest.mark.parametrize(
    "updates",
    [
        {"initial_cash_krw": 0},
        {"target_weight_cap": "1.1"},
        {"start_date": "2026-04-01"},
        {"commission_bps": -1},
    ],
)
def test_invalid_config_fails_closed(updates):
    with pytest.raises(ValidationError):
        config(**updates)


def test_daily_bar_rejects_invalid_ohlc():
    with pytest.raises(ValidationError, match="OHLC"):
        DailyBar(
            date="2026-01-02",
            symbol="005930",
            open_krw=100,
            high_krw=90,
            low_krw=80,
            close_krw=95,
            volume=1,
        )


def test_completed_result_enforces_no_submit_boundary():
    result = run()
    assert result.status is BacktestStatus.COMPLETED
    assert result.network_calls == 0
    assert result.submitted is False
    assert result.order_submission_allowed is False
    assert result.oms_submit_attempted is False
    assert all(trade.submitted is False for day in result.daily_ledger for trade in day.trades)


@pytest.mark.parametrize(
    "payload",
    [
        {"account_no": "123"},
        {"token": "unsafe"},
        {"raw_payload": {}},
        {"broker_order_id": "x"},
        {"hashkey_allowed": True},
    ],
)
def test_secret_or_execution_payload_is_rejected(payload):
    with pytest.raises(ValueError, match="unsafe"):
        assert_backtest_safe(payload)


def test_money_values_remain_decimal():
    result = run()
    assert isinstance(result.end_equity_krw, Decimal)
