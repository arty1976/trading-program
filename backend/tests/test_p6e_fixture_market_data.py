"""Tests for P6E deterministic fixture, simulated feed, and NO_TRADE policy."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.data.fixture_providers import (
    DeterministicFixtureProvider,
    FixtureProviderError,
)
from backend.data.no_trade_policy import MissingDataPolicy, NoTradeSignal
from backend.data.simulated_market_feed import (
    MarketFeedResult,
    SimulatedMarketFeed,
    SimulatedMarketFeedError,
)


SESSION_DATE = date(2026, 6, 22)


def test_fixture_provider_is_deterministic_and_network_free():
    first = DeterministicFixtureProvider().provide_ohlcv_record(
        as_of_date=SESSION_DATE
    )
    second_provider = DeterministicFixtureProvider()
    second = second_provider.provide_ohlcv_record(as_of_date=SESSION_DATE)
    assert first == second
    assert second_provider.network_calls == 0


def test_fixture_provider_rejects_invalid_symbol():
    with pytest.raises(FixtureProviderError, match="six-digit"):
        DeterministicFixtureProvider("SAMSUNG")


def test_fixture_provider_does_not_replace_zero_volatility():
    with pytest.raises(ValidationError):
        DeterministicFixtureProvider().provide_market_regime_fixture(
            as_of_date=SESSION_DATE,
            market_volatility=Decimal("0"),
        )


def test_simulated_feed_default_timestamp_is_deterministic():
    snapshot = SimulatedMarketFeed().create_snapshot(
        symbol="005930",
        as_of_date=SESSION_DATE,
        reference_price_krw="71000",
    )
    assert snapshot.observed_at.date() == SESSION_DATE
    assert snapshot.observed_at.timetz().replace(tzinfo=None) == time(15, 30)
    assert snapshot.network_calls == 0


def test_simulated_feed_missing_price_returns_no_trade():
    result = SimulatedMarketFeed().safe_create_snapshot(
        symbol="005930",
        as_of_date=SESSION_DATE,
        reference_price_krw=None,
    )
    assert result.no_trade is True
    assert result.snapshot is None
    assert "MISSING_REFERENCE_PRICE" in result.reason
    assert result.network_calls == 0


def test_simulated_feed_rejects_ohlcv_lineage_mismatch():
    record = DeterministicFixtureProvider().provide_ohlcv_record(
        as_of_date=SESSION_DATE
    )
    record["symbol"] = "000660"
    with pytest.raises(SimulatedMarketFeedError, match="SYMBOL_MISMATCH"):
        SimulatedMarketFeed().create_snapshot_from_ohlcv(
            symbol="005930",
            as_of_date=SESSION_DATE,
            ohlcv_record=record,
        )


def test_simulated_feed_does_not_default_invalid_volume():
    record = DeterministicFixtureProvider().provide_ohlcv_record(
        as_of_date=SESSION_DATE
    )
    record["volume"] = ""
    with pytest.raises(SimulatedMarketFeedError, match="MISSING_VOLUME"):
        SimulatedMarketFeed().create_snapshot_from_ohlcv(
            symbol="005930",
            as_of_date=SESSION_DATE,
            ohlcv_record=record,
        )


def test_market_feed_result_rejects_ambiguous_state():
    with pytest.raises(ValidationError, match="requires a snapshot"):
        MarketFeedResult(no_trade=False, snapshot=None)


def test_missing_data_policy_treats_blank_as_missing():
    record = DeterministicFixtureProvider().provide_ohlcv_record(
        as_of_date=SESSION_DATE
    )
    record["close_price"] = "  "
    signal = MissingDataPolicy.check_ohlcv(symbol="005930", record=record)
    assert signal is not None
    assert signal.signal == "NO_TRADE"
    assert signal.missing_fields == ["close_price"]


def test_missing_data_policy_accepts_complete_fixture_set():
    provider = DeterministicFixtureProvider()
    signal = MissingDataPolicy.check_all(
        symbol="005930",
        ohlcv_record=provider.provide_ohlcv_record(as_of_date=SESSION_DATE),
        factor_record=provider.provide_factor_inputs(as_of_date=SESSION_DATE)[0],
        regime_record=provider.provide_market_regime_inputs(
            as_of_date=SESSION_DATE
        ),
        price_history=provider.provide_price_history(as_of_date=SESSION_DATE),
    )
    assert signal is None
    assert provider.network_calls == 0


def test_no_trade_signal_is_frozen_and_normalized():
    signal = NoTradeSignal(
        symbol="005930",
        reason="missing data",
        missing_fields=["volume", "volume", " close_price "],
    )
    assert signal.missing_fields == ["close_price", "volume"]
    with pytest.raises(ValidationError):
        signal.symbol = "000660"
