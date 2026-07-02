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

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


# --------------------------------------------------------------------------- #
# P8K multi-factor extension: raw per-factor observations with injected        #
# outliers and missing values, kept separate from the baked factor_score path. #
# --------------------------------------------------------------------------- #

DEFAULT_FACTOR_NAMES = (
    "value",
    "momentum",
    "quality",
    "low_volatility",
    "liquidity",
    "flow",
)


class FactorSignalSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    signal_strength: Decimal = Field(ge=0, le=1)
    noise_volatility: Decimal = Field(default=Decimal("1.0"), ge=0)
    outlier_rate: Decimal = Field(default=Decimal("0.02"), ge=0, le=1)
    outlier_magnitude: Decimal = Field(default=Decimal("5"), ge=1)
    missing_rate: Decimal = Field(default=Decimal("0.02"), ge=0, le=1)


def default_factor_specs() -> dict[str, FactorSignalSpec]:
    """High-SNR value/quality/flow signal plus low_vol/liquidity/momentum noise.

    Informative factors carry a strong signal with low noise; the remaining
    factors are pure noise so an equal-weight baseline is diluted and a policy
    that concentrates weight on the informative factors is genuinely better.
    """
    specs = {
        "value": ("0.95", "0.25"),
        "quality": ("0.80", "0.35"),
        "flow": ("0.60", "0.45"),
        "momentum": ("0.0", "2.0"),
        "low_volatility": ("0.0", "2.0"),
        "liquidity": ("0.0", "2.0"),
    }
    return {
        name: FactorSignalSpec(
            signal_strength=Decimal(strength), noise_volatility=Decimal(noise)
        )
        for name, (strength, noise) in specs.items()
    }


class MultiFactorDataConfig(BaseModel):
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
    factor_specs: dict[str, FactorSignalSpec] = Field(default_factory=default_factor_specs)
    dataset_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("factor_specs")
    @classmethod
    def validate_specs(cls, value: dict[str, FactorSignalSpec]) -> dict[str, FactorSignalSpec]:
        if not value:
            raise ValueError("at least one factor spec is required")
        return dict(sorted(value.items()))

    @model_validator(mode="after")
    def validate_config(self) -> "MultiFactorDataConfig":
        if self.initial_price_max_krw < self.initial_price_min_krw:
            raise ValueError("initial_price_max_krw must not be below the minimum")
        fingerprint = multifactor_data_config_fingerprint(self)
        if self.dataset_fingerprint is not None and self.dataset_fingerprint != fingerprint:
            raise ValueError("multi-factor data config fingerprint mismatch")
        return self

    def as_base(self) -> SyntheticDataConfig:
        return SyntheticDataConfig(
            seed=self.seed,
            symbol_count=self.symbol_count,
            trading_days=self.trading_days,
            start_date=self.start_date,
            initial_price_min_krw=self.initial_price_min_krw,
            initial_price_max_krw=self.initial_price_max_krw,
            sector_count=self.sector_count,
            momentum_lookback=self.momentum_lookback,
            regime_schedule=list(self.regime_schedule),
        )


class MultiFactorDataset:
    """Price bars with an empty factor_score plus raw per-factor observations."""

    def __init__(
        self,
        bars: tuple[DailyBar, ...],
        raw_observations: dict[date, dict[str, dict[str, Decimal | None]]],
        factor_names: tuple[str, ...],
        dataset_fingerprint: str,
    ) -> None:
        self.bars = bars
        self.raw_observations = raw_observations
        self.factor_names = factor_names
        self.dataset_fingerprint = dataset_fingerprint


def multifactor_data_config_fingerprint(
    config: MultiFactorDataConfig | dict[str, Any],
) -> str:
    payload = (
        config.model_dump(mode="json")
        if isinstance(config, BaseModel)
        else dict(config)
    )
    payload.pop("dataset_fingerprint", None)
    return paper_fingerprint(payload)


def _standardize(values: dict[str, Decimal]) -> dict[str, Decimal]:
    items = list(values.values())
    mean = sum(items, Decimal("0")) / Decimal(len(items))
    variance = sum(((item - mean) ** 2 for item in items), Decimal("0")) / Decimal(len(items))
    std = variance.sqrt() or Decimal("1")
    return {key: (value - mean) / std for key, value in values.items()}


def generate_multifactor_dataset(config: MultiFactorDataConfig) -> MultiFactorDataset:
    rng = random.Random(config.seed)
    symbols = [f"{100000 + index:06d}" for index in range(config.symbol_count)]
    sectors = {
        symbol: f"SECTOR_{index % config.sector_count:02d}"
        for index, symbol in enumerate(symbols)
    }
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
    regimes = _regime_per_day(config.as_base())
    dates = [config.start_date + timedelta(days=offset) for offset in range(config.trading_days)]

    closes: dict[str, list[Decimal]] = {symbol: [] for symbol in symbols}
    price = dict(initial_price)
    for day_index in range(config.trading_days):
        drift, volatility = regimes[day_index].params()
        for symbol in symbols:
            shock = Decimal(str(rng.gauss(0.0, float(volatility))))
            daily_return = min(_RETURN_CAP, max(_RETURN_FLOOR, drift + bias[symbol] + shock))
            price[symbol] = _won(price[symbol] * (Decimal("1") + daily_return))
            closes[symbol].append(price[symbol])

    bias_z = _standardize(bias)
    factor_names = tuple(config.factor_specs)
    lookback = config.momentum_lookback

    bars: list[DailyBar] = []
    raw_observations: dict[date, dict[str, dict[str, Decimal | None]]] = {}
    for day_index, as_of in enumerate(dates):
        regime = regimes[day_index].regime.value
        momentum = {
            symbol: (
                (closes[symbol][day_index] / closes[symbol][day_index - lookback]) - Decimal("1")
                if day_index >= lookback and closes[symbol][day_index - lookback] > 0
                else Decimal("0")
            )
            for symbol in symbols
        }
        momentum_z = _standardize(momentum)
        raw_observations[as_of] = {}
        for symbol in symbols:
            close = closes[symbol][day_index]
            prev_close = closes[symbol][day_index - 1] if day_index else initial_price[symbol]
            gap = Decimal(str(rng.uniform(-0.01, 0.01)))
            open_price = _won(prev_close * (Decimal("1") + gap))
            high = _won(max(open_price, close) * (Decimal("1") + Decimal(str(rng.uniform(0.0, 0.02)))))
            low = _won(min(open_price, close) * (Decimal("1") - Decimal(str(rng.uniform(0.0, 0.02)))))
            high = max(high, open_price, close)
            low = min(low, open_price, close)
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
                    factor_score=None,
                    sector=sectors[symbol],
                    market_regime=regime,
                )
            )
            observations: dict[str, Decimal | None] = {}
            for name in factor_names:
                spec = config.factor_specs[name]
                base_signal = momentum_z[symbol] if name == "momentum" else bias_z[symbol]
                noise = Decimal(str(rng.gauss(0.0, float(spec.noise_volatility))))
                raw = spec.signal_strength * base_signal + noise
                if Decimal(str(rng.random())) < spec.outlier_rate:
                    sign = Decimal("1") if rng.random() < 0.5 else Decimal("-1")
                    raw = raw * spec.outlier_magnitude * sign
                if Decimal(str(rng.random())) < spec.missing_rate:
                    observations[name] = None
                else:
                    observations[name] = raw.quantize(Decimal("0.000001"))
            raw_observations[as_of][symbol] = observations

    bars.sort(key=lambda bar: (bar.date, bar.symbol))
    canonical_raw = {
        day.isoformat(): {
            symbol: {
                name: (None if value is None else format(value, "f"))
                for name, value in observations.items()
            }
            for symbol, observations in symbol_map.items()
        }
        for day, symbol_map in raw_observations.items()
    }
    fingerprint = paper_fingerprint(
        {
            "bars": [bar.model_dump(mode="json") for bar in bars],
            "raw_observations": canonical_raw,
        }
    )
    return MultiFactorDataset(tuple(bars), raw_observations, factor_names, fingerprint)
