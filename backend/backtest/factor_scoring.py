"""P8K versioned factor scoring policies applied to multi-factor datasets.

A ``FactorScoringPolicy`` turns raw per-factor observations into a single
cross-sectional ``factor_score`` in [0,1] (percentile-remapped so it stays
compatible with the P8H EXIT_SCORE_DECAY absolute threshold). Weights are fixed
per policy — no IC-based optimisation — so improved-vs-baseline comparison never
introduces in-sample data snooping.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.backtest.metrics import _rank, calculate_rank_ic
from backend.backtest.models import DailyBar
from backend.backtest.synthetic_data import MultiFactorDataset, SyntheticDataset
from backend.paper_trading.ledger_models import paper_fingerprint


class Normalization(StrEnum):
    FIXED_CLAMP = "FIXED_CLAMP"
    RANK = "RANK"
    ZSCORE = "ZSCORE"


class MissingAction(StrEnum):
    EXCLUDE = "EXCLUDE"


class SectorFallback(StrEnum):
    GLOBAL = "GLOBAL"
    EXCLUDE = "EXCLUDE"


class FactorScoringPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str = Field(min_length=1, max_length=120)
    normalization: Normalization
    winsorize_enabled: bool = False
    winsorize_lower_pct: Decimal = Field(default=Decimal("0.01"), ge=0, le=1)
    winsorize_upper_pct: Decimal = Field(default=Decimal("0.99"), ge=0, le=1)
    missing_action: MissingAction = MissingAction.EXCLUDE
    min_cross_section: int = Field(default=5, ge=2, le=1000)
    sector_neutralize: bool = False
    min_sector_size: int = Field(default=3, ge=1, le=1000)
    sector_fallback: SectorFallback = SectorFallback.GLOBAL
    factor_weights: dict[str, Decimal]
    fixed_clamp_scale: Decimal = Field(default=Decimal("0.25"))
    fixed_clamp_offset: Decimal = Field(default=Decimal("0.5"))
    zscore_clamp: Decimal = Field(default=Decimal("3"), gt=0)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("factor_weights")
    @classmethod
    def validate_weights(cls, value: dict[str, Decimal]) -> dict[str, Decimal]:
        if not value:
            raise ValueError("factor_weights must not be empty")
        if any(weight < 0 for weight in value.values()):
            raise ValueError("factor weights must be non-negative")
        total = sum(value.values(), Decimal("0"))
        if abs(total - Decimal("1")) > Decimal("0.000001"):
            raise ValueError("factor weights must sum to 1")
        return dict(sorted(value.items()))

    @model_validator(mode="after")
    def validate_policy(self) -> "FactorScoringPolicy":
        if self.winsorize_upper_pct <= self.winsorize_lower_pct:
            raise ValueError("winsorize_upper_pct must exceed winsorize_lower_pct")
        fingerprint = factor_scoring_policy_fingerprint(self)
        if self.output_fingerprint is not None and self.output_fingerprint != fingerprint:
            raise ValueError("factor scoring policy fingerprint mismatch")
        return self


def baseline_factor_scoring_policy(
    factor_names: tuple[str, ...], *, policy_version: str = "baseline.v1"
) -> FactorScoringPolicy:
    """Equal-weight fixed-clamp scoring — reproduces the legacy scoring shape."""
    weight = (Decimal("1") / Decimal(len(factor_names))).quantize(Decimal("0.00000001"))
    weights = {name: weight for name in factor_names}
    # Absorb the rounding remainder into the first factor so weights sum to 1.
    remainder = Decimal("1") - sum(weights.values(), Decimal("0"))
    first = sorted(factor_names)[0]
    weights[first] = weights[first] + remainder
    return FactorScoringPolicy(
        policy_version=policy_version,
        normalization=Normalization.FIXED_CLAMP,
        winsorize_enabled=False,
        sector_neutralize=False,
        factor_weights=weights,
    )


def factor_scoring_policy_fingerprint(
    policy: FactorScoringPolicy | dict[str, Any],
) -> str:
    payload = (
        policy.model_dump(mode="json")
        if isinstance(policy, BaseModel)
        else dict(policy)
    )
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def score_dataset(
    policy: FactorScoringPolicy, dataset: MultiFactorDataset
) -> SyntheticDataset:
    factors = list(policy.factor_weights)
    scores_by_day: dict[date, dict[str, Decimal]] = {}
    by_day_symbols: dict[date, dict[str, DailyBar]] = {}
    for bar in dataset.bars:
        by_day_symbols.setdefault(bar.date, {})[bar.symbol] = bar

    for day, symbol_bars in by_day_symbols.items():
        observations = dataset.raw_observations.get(day, {})
        valid = {
            symbol: observations[symbol]
            for symbol in symbol_bars
            if symbol in observations
            and all(observations[symbol].get(name) is not None for name in factors)
        }
        sectors = {symbol: symbol_bars[symbol].sector or "UNCLASSIFIED" for symbol in valid}
        if policy.sector_neutralize and policy.sector_fallback is SectorFallback.EXCLUDE:
            counts: dict[str, int] = {}
            for sector in sectors.values():
                counts[sector] = counts.get(sector, 0) + 1
            valid = {
                symbol: values
                for symbol, values in valid.items()
                if counts[sectors[symbol]] >= policy.min_sector_size
            }
            sectors = {symbol: sectors[symbol] for symbol in valid}
        if len(valid) < policy.min_cross_section:
            continue

        normalized_by_factor: dict[str, dict[str, Decimal]] = {}
        for name in factors:
            raw = {symbol: Decimal(valid[symbol][name]) for symbol in valid}
            if policy.winsorize_enabled:
                raw = _winsorize(raw, policy.winsorize_lower_pct, policy.winsorize_upper_pct)
            normalized = _normalize(policy, raw)
            if policy.sector_neutralize:
                normalized = _sector_neutralize(policy, normalized, sectors)
            normalized_by_factor[name] = normalized

        composite = {
            symbol: sum(
                (policy.factor_weights[name] * normalized_by_factor[name][symbol] for name in factors),
                Decimal("0"),
            )
            for symbol in valid
        }
        scores_by_day[day] = _percentile_remap(composite)

    bars: list[DailyBar] = []
    for bar in dataset.bars:
        score = scores_by_day.get(bar.date, {}).get(bar.symbol)
        bars.append(
            bar.model_copy(
                update={
                    "factor_score": None if score is None else score.quantize(Decimal("0.000001"))
                }
            )
        )
    bars.sort(key=lambda item: (item.date, item.symbol))
    fingerprint = paper_fingerprint([bar.model_dump(mode="json") for bar in bars])
    return SyntheticDataset(tuple(bars), fingerprint)


def factor_raw_rank_ic(
    dataset: MultiFactorDataset,
) -> dict[str, tuple[Decimal, int]]:
    """Per-factor rank IC of the raw observation vs next-day return."""
    close_prices: dict[date, dict[str, Decimal]] = {}
    for bar in dataset.bars:
        close_prices.setdefault(bar.date, {})[bar.symbol] = bar.close_krw
    table: dict[str, tuple[Decimal, int]] = {}
    for name in dataset.factor_names:
        observations: dict[date, dict[str, Decimal]] = {}
        for day, symbol_map in dataset.raw_observations.items():
            for symbol, values in symbol_map.items():
                value = values.get(name)
                if value is not None:
                    observations.setdefault(day, {})[symbol] = Decimal(value)
        table[name] = calculate_rank_ic(observations, close_prices)
    return table


def composite_rank_ic(scored: SyntheticDataset) -> tuple[Decimal, int]:
    factor_observations: dict[date, dict[str, Decimal]] = {}
    close_prices: dict[date, dict[str, Decimal]] = {}
    for bar in scored.bars:
        if bar.factor_score is not None:
            factor_observations.setdefault(bar.date, {})[bar.symbol] = bar.factor_score
            close_prices.setdefault(bar.date, {})[bar.symbol] = bar.close_krw
    return calculate_rank_ic(factor_observations, close_prices)


def _winsorize(
    values: dict[str, Decimal], lower_pct: Decimal, upper_pct: Decimal
) -> dict[str, Decimal]:
    ordered = sorted(values.values())
    count = len(ordered)
    lower_index = int(lower_pct * Decimal(count - 1))
    upper_index = int(upper_pct * Decimal(count - 1))
    lower = ordered[lower_index]
    upper = ordered[upper_index]
    return {symbol: min(upper, max(lower, value)) for symbol, value in values.items()}


def _normalize(
    policy: FactorScoringPolicy, values: dict[str, Decimal]
) -> dict[str, Decimal]:
    if policy.normalization is Normalization.FIXED_CLAMP:
        return {
            symbol: _clamp01(value * policy.fixed_clamp_scale + policy.fixed_clamp_offset)
            for symbol, value in values.items()
        }
    if policy.normalization is Normalization.RANK:
        symbols = list(values)
        ranks = _rank([values[symbol] for symbol in symbols])
        denominator = Decimal(len(symbols) - 1) if len(symbols) > 1 else Decimal("1")
        return {
            symbol: (rank / denominator if len(symbols) > 1 else Decimal("0.5"))
            for symbol, rank in zip(symbols, ranks, strict=True)
        }
    items = list(values.values())
    mean = sum(items, Decimal("0")) / Decimal(len(items))
    variance = sum(((item - mean) ** 2 for item in items), Decimal("0")) / Decimal(len(items))
    std = variance.sqrt() or Decimal("1")
    clamp = policy.zscore_clamp
    return {
        symbol: min(clamp, max(-clamp, (value - mean) / std))
        for symbol, value in values.items()
    }


def _sector_neutralize(
    policy: FactorScoringPolicy,
    values: dict[str, Decimal],
    sectors: dict[str, str],
) -> dict[str, Decimal]:
    groups: dict[str, list[str]] = {}
    for symbol, sector in sectors.items():
        groups.setdefault(sector, []).append(symbol)
    global_mean = sum(values.values(), Decimal("0")) / Decimal(len(values))
    result: dict[str, Decimal] = {}
    for sector, members in groups.items():
        if len(members) < policy.min_sector_size:
            # GLOBAL fallback: neutralise against the global mean instead.
            for symbol in members:
                result[symbol] = values[symbol] - global_mean
            continue
        sector_mean = sum((values[symbol] for symbol in members), Decimal("0")) / Decimal(len(members))
        for symbol in members:
            result[symbol] = values[symbol] - sector_mean
    return result


def _percentile_remap(values: dict[str, Decimal]) -> dict[str, Decimal]:
    symbols = list(values)
    if len(symbols) == 1:
        return {symbols[0]: Decimal("0.5")}
    ranks = _rank([values[symbol] for symbol in symbols])
    denominator = Decimal(len(symbols) - 1)
    return {
        symbol: rank / denominator
        for symbol, rank in zip(symbols, ranks, strict=True)
    }


def _clamp01(value: Decimal) -> Decimal:
    return min(Decimal("1"), max(Decimal("0"), value))
