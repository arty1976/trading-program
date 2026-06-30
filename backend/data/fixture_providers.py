"""Deterministic fixture providers for OHLCV, factor, and regime data.

These providers supply deterministic test data for P5J dry-run and P6A fill engine.
No network calls are made. All data is deterministic and reproducible.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.logging_utils import get_logger

logger = get_logger(__name__)


class FixtureProviderError(RuntimeError):
    """Raised when fixture data is missing or invalid."""


class OHLCVFixture(BaseModel):
    """Deterministic OHLCV fixture record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    trade_date: date
    open_price: Decimal = Field(gt=0)
    high_price: Decimal = Field(gt=0)
    low_price: Decimal = Field(gt=0)
    close_price: Decimal = Field(gt=0)
    volume: int = Field(ge=0)
    trading_value: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def validate_ohlc(self) -> "OHLCVFixture":
        if self.high_price < max(self.open_price, self.close_price, self.low_price):
            raise ValueError("high_price must be the highest OHLC value")
        if self.low_price > min(self.open_price, self.close_price, self.high_price):
            raise ValueError("low_price must be the lowest OHLC value")
        return self


class FactorInputFixture(BaseModel):
    """Deterministic factor input fixture record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    as_of_date: date
    market_cap: Decimal = Field(gt=0)
    foreign_net_buy: Decimal
    institution_net_buy: Decimal


class MarketRegimeFixture(BaseModel):
    """Deterministic market regime fixture."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    index_close: Decimal = Field(gt=0)
    index_ma20: Decimal = Field(gt=0)
    index_ma60: Decimal = Field(gt=0)
    advancers: int = Field(ge=0)
    decliners: int = Field(ge=0)
    market_volatility: Decimal = Field(gt=0)
    crisis_indicator: bool = False

    @model_validator(mode="after")
    def validate_breadth(self) -> "MarketRegimeFixture":
        if self.advancers + self.decliners <= 0:
            raise ValueError("advancers + decliners must be positive")
        return self


class PriceHistoryFixture(BaseModel):
    """Deterministic price history fixture for momentum calculation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    trade_date: date
    close_price: Decimal = Field(gt=0)
    volume: int = Field(gt=0)
    trading_value: Decimal = Field(gt=0)


class DeterministicFixtureProvider:
    """Provides deterministic fixture data for P5J dry-run and P6A fill engine.

    All data is deterministic and reproducible. No network calls.
    Same inputs always produce the same outputs.
    """

    DEFAULT_SYMBOL = "005930"

    _BASE_PRICES = (68000, 69000, 71000)
    _BASE_VOLUMES = (11_000_000, 11_800_000, 12_500_000)
    _BASE_VALUES = (748_000_000_000, 814_200_000_000, 884_000_000_000)

    def __init__(self, symbol: str = DEFAULT_SYMBOL) -> None:
        if not re.fullmatch(r"\d{6}", symbol.strip() if symbol else ""):
            raise FixtureProviderError("symbol must be a six-digit stock code")
        self.symbol = symbol.strip()
        self._network_calls = 0

    @property
    def network_calls(self) -> int:
        return self._network_calls

    def provide_price_history(
        self,
        *,
        as_of_date: date,
        days: int = 3,
    ) -> list[dict[str, Any]]:
        """Provide deterministic price history for factor calculation.

        Returns a list of dicts with keys: symbol, trade_date, close_price,
        volume, trading_value. All values are deterministic.
        """
        if days < 2:
            raise FixtureProviderError(
                f"PRICE_HISTORY_TOO_SHORT:{self.symbol}:minimum 2 days required, got {days}"
            )

        records: list[dict[str, Any]] = []
        for i in range(days):
            offset = days - 1 - i
            trade_date = as_of_date - timedelta(days=offset)
            idx = min(i, len(self._BASE_PRICES) - 1)
            records.append(
                {
                    "symbol": self.symbol,
                    "trade_date": trade_date.isoformat(),
                    "close_price": str(self._BASE_PRICES[idx]),
                    "volume": self._BASE_VOLUMES[idx],
                    "trading_value": str(self._BASE_VALUES[idx]),
                }
            )

        self._network_calls = 0
        return records

    def provide_price_history_fixtures(
        self,
        *,
        as_of_date: date,
        days: int = 3,
    ) -> list[PriceHistoryFixture]:
        """Provide deterministic price history as typed fixtures."""
        records = self.provide_price_history(as_of_date=as_of_date, days=days)
        return [
            PriceHistoryFixture(
                symbol=str(r["symbol"]),
                trade_date=date.fromisoformat(str(r["trade_date"])),
                close_price=Decimal(str(r["close_price"])),
                volume=int(r["volume"]),
                trading_value=Decimal(str(r["trading_value"])),
            )
            for r in records
        ]

    def provide_factor_inputs(
        self,
        *,
        as_of_date: date,
    ) -> list[dict[str, Any]]:
        """Provide deterministic factor inputs.

        Returns a list with one dict containing: symbol, as_of_date,
        market_cap, foreign_net_buy, institution_net_buy.
        """
        self._network_calls = 0
        return [
            {
                "symbol": self.symbol,
                "as_of_date": as_of_date.isoformat(),
                "market_cap": "420000000000000",
                "foreign_net_buy": "4000000000",
                "institution_net_buy": "3000000000",
            }
        ]

    def provide_factor_input_fixtures(
        self,
        *,
        as_of_date: date,
    ) -> list[FactorInputFixture]:
        """Provide deterministic factor inputs as typed fixtures."""
        records = self.provide_factor_inputs(as_of_date=as_of_date)
        return [
            FactorInputFixture(
                symbol=str(r["symbol"]),
                as_of_date=date.fromisoformat(str(r["as_of_date"])),
                market_cap=Decimal(str(r["market_cap"])),
                foreign_net_buy=Decimal(str(r["foreign_net_buy"])),
                institution_net_buy=Decimal(str(r["institution_net_buy"])),
            )
            for r in records
        ]

    def provide_market_regime_inputs(
        self,
        *,
        as_of_date: date,
        market_volatility: Decimal | None = None,
    ) -> dict[str, Any]:
        """Provide deterministic market regime inputs.

        Returns a dict with: as_of_date, index_close, index_ma20, index_ma60,
        advancers, decliners, market_volatility, crisis_indicator.
        """
        self._network_calls = 0
        return {
            "as_of_date": as_of_date.isoformat(),
            "index_close": "3200",
            "index_ma20": "3150",
            "index_ma60": "3000",
            "advancers": 600,
            "decliners": 300,
            "market_volatility": str(
                Decimal("0.015") if market_volatility is None else market_volatility
            ),
            "crisis_indicator": False,
        }

    def provide_market_regime_fixture(
        self,
        *,
        as_of_date: date,
        market_volatility: Decimal | None = None,
    ) -> MarketRegimeFixture:
        """Provide deterministic market regime as a typed fixture."""
        record = self.provide_market_regime_inputs(
            as_of_date=as_of_date,
            market_volatility=market_volatility,
        )
        return MarketRegimeFixture(
            as_of_date=date.fromisoformat(str(record["as_of_date"])),
            index_close=Decimal(str(record["index_close"])),
            index_ma20=Decimal(str(record["index_ma20"])),
            index_ma60=Decimal(str(record["index_ma60"])),
            advancers=int(record["advancers"]),
            decliners=int(record["decliners"]),
            market_volatility=Decimal(str(record["market_volatility"])),
            crisis_indicator=bool(record["crisis_indicator"]),
        )

    def provide_ohlcv_fixture(
        self,
        *,
        as_of_date: date,
    ) -> OHLCVFixture:
        """Provide a single deterministic OHLCV fixture."""
        self._network_calls = 0
        return OHLCVFixture(
            symbol=self.symbol,
            trade_date=as_of_date,
            open_price=Decimal("70000"),
            high_price=Decimal("72000"),
            low_price=Decimal("69500"),
            close_price=Decimal("71000"),
            volume=12_500_000,
            trading_value=Decimal("884000000000"),
        )

    def provide_ohlcv_record(
        self,
        *,
        as_of_date: date,
    ) -> dict[str, Any]:
        """Provide a single deterministic OHLCV record as a dict."""
        fixture = self.provide_ohlcv_fixture(as_of_date=as_of_date)
        return {
            "symbol": fixture.symbol,
            "trade_date": fixture.trade_date.isoformat(),
            "open_price": str(fixture.open_price),
            "high_price": str(fixture.high_price),
            "low_price": str(fixture.low_price),
            "close_price": str(fixture.close_price),
            "volume": fixture.volume,
            "trading_value": str(fixture.trading_value),
        }
