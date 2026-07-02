from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.backtest.synthetic_data import (
    FactorSignalSpec,
    generate_multifactor_dataset,
    multifactor_data_config_fingerprint,
)
from backend.tests.p8k_fixtures import multifactor_config


def test_same_seed_is_deterministic():
    config = multifactor_config(seed=21)
    a = generate_multifactor_dataset(config)
    b = generate_multifactor_dataset(config)
    assert a.dataset_fingerprint == b.dataset_fingerprint
    assert len(a.bars) == 16 * 240
    assert all(bar.factor_score is None for bar in a.bars)


def test_different_seed_differs():
    a = generate_multifactor_dataset(multifactor_config(seed=1))
    b = generate_multifactor_dataset(multifactor_config(seed=2))
    assert a.dataset_fingerprint != b.dataset_fingerprint


def test_missing_values_are_injected():
    dataset = generate_multifactor_dataset(
        multifactor_config(seed=5, symbol_count=8, trading_days=60)
    )
    missing = 0
    total = 0
    for symbol_map in dataset.raw_observations.values():
        for observations in symbol_map.values():
            for value in observations.values():
                total += 1
                missing += value is None
    assert total > 0
    assert missing > 0  # injected at the default missing_rate


def test_outliers_are_present():
    config = multifactor_config(
        seed=5,
        symbol_count=8,
        trading_days=60,
        factor_specs={
            "value": FactorSignalSpec(
                signal_strength=Decimal("0.5"),
                outlier_rate=Decimal("0.2"),
                outlier_magnitude=Decimal("8"),
                missing_rate=Decimal("0"),
            )
        },
    )
    dataset = generate_multifactor_dataset(config)
    values = [
        abs(observations["value"])
        for symbol_map in dataset.raw_observations.values()
        for observations in symbol_map.values()
        if observations["value"] is not None
    ]
    assert max(values) > Decimal("5")  # outlier magnitude blew a value out


def test_config_fingerprint_mismatch_is_rejected():
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        multifactor_config(seed=3, dataset_fingerprint="f" * 64)


def test_config_fingerprint_roundtrip():
    config = multifactor_config(seed=4)
    fingerprint = multifactor_data_config_fingerprint(config)
    revalidated = multifactor_config(seed=4, dataset_fingerprint=fingerprint)
    assert revalidated.dataset_fingerprint == fingerprint
