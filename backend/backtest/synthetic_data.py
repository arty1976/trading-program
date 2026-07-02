"""Deterministic synthetic OHLC + factor dataset generator for P8J.

Uses only ``random.Random(seed)`` from the standard library so the same seed and
configuration always produce identical bars (and dataset fingerprint). No numpy,
no wall clock, no network. Prices carry a persistent per-symbol drift bias that
the factor score reflects, so a well-parameterised strategy has genuine
cross-sectional signal to detect across walk-forward windows.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.backtest.models import DailyBar
from backend.paper_trading.ledger_models import paper_fingerprint


WON = Decimal("1")
_RETURN_FLOOR = Decimal("-0.30")
_RETURN_CAP = Decimal("0.30")


class SyntheticRegime(StrEnum):
    RISK_ON = "RISK_ON"
    NEUTRAL = "NEUTRAL"
    RISK_OFF = "RISK_OFF"
    CRISIS = "CRISIS"
    KILL_SWITCH = "KILL_SWITCH"


# Baseline daily drift / volatility per regime (overridable per segment).
_REGIME_TABLE: dict[SyntheticRegime, tuple[Decimal, Decimal]] = {
    SyntheticRegime.RISK_ON: (Decimal("0.0015"), Decimal("0.015")),
    SyntheticRegime.NEUTRAL: (Decimal("0.0003"), Decimal("0.012")),
    SyntheticRegime.RISK_OFF: (Decimal("-0.0010"), Decimal("0.020")),
    SyntheticRegime.CRISIS: (Decimal("-0.0120"), Decimal("0.035")),
    SyntheticRegime.KILL_SWITCH: (Decimal("-0.0050"), Decimal("0.025")),
}


class RegimeSegment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    regime: SyntheticRegime
    days: int = Field(gt=0, le=2000)
    drift_per_day: Decimal | None = None
    volatility: Decimal | None = Field(default=None, ge=0)

    def params(self) -> tuple[Decimal, Decimal]:
        drift, volatility = _REGIME_TABLE[self.regime]
        return (
            self.drift_per_day if self.drift_per_day is not None else drift,
            self.volatility if self.volatility is not None else volatility,
        )


class SyntheticDataConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seed: int = Field(ge=0)
    symbol_count: int = Field(default=12, ge=2, le=100)
    trading_days: int = Field(default=240, ge=20, le=2000)
    start_date: date
    initial_price_min_krw: Decimal = Field(default=Decimal("10000"), gt=0)
    initial_price_max_krw: Decimal = Field(default=Decimal("90000"), gt=0)
    sector_count: int = Field(default=4, ge=1, le=20)
    momentum_lookback: int = Field(default=10, ge=1, le=120)
    regime_schedule: list[RegimeSegment] = Field(default_factory=list)
    dataset_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_config(self) -> "SyntheticDataConfig":
        if self.initial_price_max_krw < self.initial_price_min_krw:
            raise ValueError("initial_price_max_krw must not be below the minimum")
        fingerprint = synthetic_data_config_fingerprint(self)
        if self.dataset_fingerprint is not None and self.dataset_fingerprint != fingerprint:
            raise ValueError("synthetic data config fingerprint mismatch")
        return self


class SyntheticDataset:
    """A generated dataset of typed :class:`DailyBar` rows plus its fingerprint."""

    def __init__(self, bars: tuple[DailyBar, ...], dataset_fingerprint: str) -> None:
        self.bars = bars
        self.dataset_fingerprint = dataset_fingerprint


def synthetic_data_config_fingerprint(
    config: SyntheticDataConfig | dict[str, Any],
) -> str:
    payload = (
        config.model_dump(mode="json")
        if isinstance(config, BaseModel)
        else dict(config)
    )
    payload.pop("dataset_fingerprint", None)
    return paper_fingerprint(payload)


def _won(value: Decimal) -> Decimal:
    quantized = Decimal(value).quantize(WON, rounding=ROUND_HALF_UP)
    return quantized if quantized > 0 else WON


def _clamp01(value: Decimal) -> Decimal:
    return min(Decimal("1"), max(Decimal("0"), value))


def _regime_per_day(config: SyntheticDataConfig) -> list[RegimeSegment]:
    schedule = list(config.regime_schedule) or _default_schedule(config.trading_days)
    days: list[RegimeSegment] = []
    for segment in schedule:
        days.extend([segment] * segment.days)
    if not days:
        days = [RegimeSegment(regime=SyntheticRegime.NEUTRAL, days=1)]
    while len(days) < config.trading_days:
        days.append(days[-1])
    return days[: config.trading_days]


def _default_schedule(trading_days: int) -> list[RegimeSegment]:
    template = [
        (SyntheticRegime.RISK_ON, 0.34),
        (SyntheticRegime.NEUTRAL, 0.26),
        (SyntheticRegime.RISK_OFF, 0.20),
        (SyntheticRegime.RISK_ON, 0.20),
    ]
    segments: list[RegimeSegment] = []
    assigned = 0
    for index, (regime, share) in enumerate(template):
        days = (
            trading_days - assigned
            if index == len(template) - 1
            else max(1, int(trading_days * share))
        )
        segments.append(RegimeSegment(regime=regime, days=days))
        assigned += days
    return segments


def generate_synthetic_dataset(config: SyntheticDataConfig) -> SyntheticDataset:
    rng = random.Random(config.seed)
    symbols = [f"{100000 + index:06d}" for index in range(config.symbol_count)]
    sectors = {
        symbol: f"SECTOR_{index % config.sector_count:02d}"
        for index, symbol in enumerate(symbols)
    }
    # Persistent per-symbol drift bias in [-0.002, +0.002]; the factor score is a
    # monotone function of this bias so higher scores predict higher returns.
    bias = {symbol: Decimal(str(rng.uniform(-0.002, 0.002))) for symbol in symbols}
    initial_price = {
        symbol: _won(
            Decimal(
                str(
                    rng.uniform(
                        float(config.initial_price_min_krw),
                        float(config.initial_price_max_krw),
                    )
                )
            )
        )
        for symbol in symbols
    }
    regimes = _regime_per_day(config)
    dates = [config.start_date + timedelta(days=offset) for offset in range(config.trading_days)]

    closes: dict[str, list[Decimal]] = {symbol: [] for symbol in symbols}
    price = dict(initial_price)
    daily_regime_params = [segment.params() for segment in regimes]
    for day_index in range(config.trading_days):
        drift, volatility = daily_regime_params[day_index]
        for symbol in symbols:
            shock = Decimal(str(rng.gauss(0.0, float(volatility))))
            daily_return = drift + bias[symbol] + shock
            daily_return = min(_RETURN_CAP, max(_RETURN_FLOOR, daily_return))
            price[symbol] = _won(price[symbol] * (Decimal("1") + daily_return))
            closes[symbol].append(price[symbol])

    bias_values = [bias[symbol] for symbol in symbols]
    min_bias, max_bias = min(bias_values), max(bias_values)
    bias_span = (max_bias - min_bias) or Decimal("1")

    bars: list[DailyBar] = []
    lookback = config.momentum_lookback
    for day_index, as_of in enumerate(dates):
        regime = regimes[day_index].regime.value
        for symbol in symbols:
            close = closes[symbol][day_index]
            prev_close = closes[symbol][day_index - 1] if day_index else initial_price[symbol]
            gap = Decimal(str(rng.uniform(-0.01, 0.01)))
            open_price = _won(prev_close * (Decimal("1") + gap))
            high = _won(max(open_price, close) * (Decimal("1") + Decimal(str(rng.uniform(0.0, 0.02)))))
            low = _won(min(open_price, close) * (Decimal("1") - Decimal(str(rng.uniform(0.0, 0.02)))))
            high = max(high, open_price, close)
            low = min(low, open_price, close)
            if day_index >= lookback:
                base = closes[symbol][day_index - lookback]
                momentum = (close / base) - Decimal("1") if base > 0 else Decimal("0")
            else:
                momentum = Decimal("0")
            normalized_bias = (bias[symbol] - min_bias) / bias_span  # 0..1
            factor_score = _clamp01(
                Decimal("0.20")
                + Decimal("0.55") * normalized_bias
                + Decimal("0.6") * momentum
                + Decimal(str(rng.uniform(-0.03, 0.03)))
            )
            volume = 10_000 + rng.randint(0, 90_000)
            bars.append(
                DailyBar(
                    date=as_of,
                    symbol=symbol,
                    open_krw=open_price,
                    high_krw=high,
                    low_krw=low,
                    close_krw=close,
                    volume=volume,
                    market_cap=_won(close * Decimal(volume)),
                    factor_score=factor_score.quantize(Decimal("0.000001")),
                    sector=sectors[symbol],
                    market_regime=regime,
                )
            )

    bars.sort(key=lambda bar: (bar.date, bar.symbol))
    fingerprint = paper_fingerprint([bar.model_dump(mode="json") for bar in bars])
    return SyntheticDataset(tuple(bars), fingerprint)
