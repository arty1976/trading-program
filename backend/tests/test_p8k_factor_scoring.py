from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.backtest.engine import BacktestEngine, BacktestInputs
from backend.backtest.models import BacktestStatus
from backend.backtest.synthetic_data import FactorSignalSpec, generate_multifactor_dataset
from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    Normalization,
    _normalize,
    _percentile_remap,
    _winsorize,
    score_dataset,
)
from backend.tests.p8k_fixtures import (
    base_backtest_config,
    improved_policy,
    multifactor_config,
)


def test_winsorize_clamps_outliers():
    values = {
        "a": Decimal("-100"),
        "b": Decimal("1"),
        "c": Decimal("2"),
        "d": Decimal("3"),
        "e": Decimal("100"),
    }
    clamped = _winsorize(values, Decimal("0.25"), Decimal("0.75"))
    assert clamped["a"] == Decimal("1")  # clamped up to the lower order statistic
    assert clamped["e"] == Decimal("3")  # clamped down to the upper order statistic
    assert clamped["c"] == Decimal("2")  # inliers unchanged


def test_rank_normalization_hand_case():
    policy = FactorScoringPolicy(
        policy_version="t", normalization=Normalization.RANK,
        factor_weights={"value": Decimal("1")},
    )
    normalized = _normalize(policy, {"a": Decimal("1"), "b": Decimal("2"), "c": Decimal("3")})
    assert normalized == {"a": Decimal("0"), "b": Decimal("0.5"), "c": Decimal("1")}


def test_zscore_normalization_is_clamped():
    policy = FactorScoringPolicy(
        policy_version="t", normalization=Normalization.ZSCORE, zscore_clamp=Decimal("1"),
        factor_weights={"value": Decimal("1")},
    )
    normalized = _normalize(
        policy, {"a": Decimal("-50"), "b": Decimal("0"), "c": Decimal("50")}
    )
    assert all(Decimal("-1") <= value <= Decimal("1") for value in normalized.values())


def test_percentile_remap_is_uniform():
    remapped = _percentile_remap({"a": Decimal("5"), "b": Decimal("1"), "c": Decimal("3")})
    assert remapped == {"a": Decimal("1"), "b": Decimal("0"), "c": Decimal("0.5")}


def test_weights_must_sum_to_one():
    with pytest.raises(ValidationError, match="sum to 1"):
        FactorScoringPolicy(
            policy_version="t", normalization=Normalization.RANK,
            factor_weights={"value": Decimal("0.4"), "quality": Decimal("0.4")},
        )


def test_weights_must_be_non_negative():
    with pytest.raises(ValidationError, match="non-negative"):
        FactorScoringPolicy(
            policy_version="t", normalization=Normalization.RANK,
            factor_weights={"value": Decimal("1.5"), "quality": Decimal("-0.5")},
        )


def test_missing_symbol_is_excluded_from_cross_section():
    dataset = generate_multifactor_dataset(
        multifactor_config(
            seed=5,
            symbol_count=12,
            trading_days=40,
            factor_specs={
                "value": FactorSignalSpec(
                    signal_strength=Decimal("0.6"), missing_rate=Decimal("0.15")
                )
            },
        )
    )
    scored = score_dataset(improved_single_factor_policy(), dataset)
    scores = [bar.factor_score for bar in scored.bars]
    assert any(score is None for score in scores)
    assert any(score is not None for score in scores)
    # A symbol missing its raw value on a day must receive no score that day.
    for bar in scored.bars:
        observations = dataset.raw_observations[bar.date].get(bar.symbol, {})
        if observations.get("value") is None:
            assert bar.factor_score is None


def test_min_cross_section_fails_closed():
    dataset = generate_multifactor_dataset(
        multifactor_config(seed=5, symbol_count=4, trading_days=40)
    )
    policy = FactorScoringPolicy(
        policy_version="t",
        normalization=Normalization.RANK,
        min_cross_section=5,
        factor_weights={name: weight for name, weight in _equal_weights().items()},
    )
    scored = score_dataset(policy, dataset)
    assert all(bar.factor_score is None for bar in scored.bars)


def test_composite_is_in_unit_interval_and_exit_compatible():
    dataset = generate_multifactor_dataset(multifactor_config(seed=7, trading_days=180))
    scored = score_dataset(improved_policy(), dataset)
    values = [bar.factor_score for bar in scored.bars if bar.factor_score is not None]
    assert values and all(Decimal("0") <= value <= Decimal("1") for value in values)
    config = base_backtest_config(
        start_date=scored.bars[0].date,
        end_date=scored.bars[-1].date,
        score_decay_exit_threshold="0.40",
    )
    result = BacktestEngine().run(
        config, BacktestInputs(scored.bars, scored.dataset_fingerprint)
    )
    assert result.status is BacktestStatus.COMPLETED


def _equal_weights():
    names = tuple(multifactor_config().factor_specs)
    weight = (Decimal("1") / Decimal(len(names))).quantize(Decimal("0.00000001"))
    weights = {name: weight for name in names}
    weights[sorted(names)[0]] += Decimal("1") - sum(weights.values(), Decimal("0"))
    return weights


def improved_single_factor_policy() -> FactorScoringPolicy:
    return FactorScoringPolicy(
        policy_version="single.v1",
        normalization=Normalization.RANK,
        min_cross_section=3,
        factor_weights={"value": Decimal("1")},
    )
