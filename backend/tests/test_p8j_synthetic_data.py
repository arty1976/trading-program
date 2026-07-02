from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from backend.backtest.synthetic_data import (
    RegimeSegment,
    SyntheticRegime,
    generate_synthetic_dataset,
    synthetic_data_config_fingerprint,
)
from backend.tests.p8j_fixtures import dataset_config


def test_same_seed_is_deterministic():
    config = dataset_config(seed=21)
    first = generate_synthetic_dataset(config)
    second = generate_synthetic_dataset(config)
    assert first.dataset_fingerprint == second.dataset_fingerprint
    assert len(first.bars) == 8 * 300


def test_different_seed_differs():
    a = generate_synthetic_dataset(dataset_config(seed=1))
    b = generate_synthetic_dataset(dataset_config(seed=2))
    assert a.dataset_fingerprint != b.dataset_fingerprint


def test_ohlc_integrity_and_positive_prices():
    dataset = generate_synthetic_dataset(dataset_config(seed=5, symbol_count=6, trading_days=60))
    for bar in dataset.bars:
        assert bar.high_krw >= max(bar.open_krw, bar.close_krw, bar.low_krw)
        assert bar.low_krw <= min(bar.open_krw, bar.close_krw, bar.high_krw)
        assert bar.open_krw > 0 and bar.close_krw > 0
        assert bar.factor_score is not None and bar.market_regime is not None


def test_regime_schedule_is_reflected():
    dataset = generate_synthetic_dataset(
        dataset_config(
            seed=9,
            symbol_count=4,
            trading_days=40,
            regime_schedule=[
                RegimeSegment(regime=SyntheticRegime.RISK_ON, days=20),
                RegimeSegment(regime=SyntheticRegime.CRISIS, days=20),
            ],
        )
    )
    regimes = {bar.market_regime for bar in dataset.bars}
    assert "RISK_ON" in regimes and "CRISIS" in regimes
    crisis_dates = {bar.date for bar in dataset.bars if bar.market_regime == "CRISIS"}
    assert len(crisis_dates) == 20


def test_config_fingerprint_mismatch_is_rejected():
    payload = dataset_config(seed=3).model_dump(mode="json")
    payload["dataset_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        dataset_config(seed=3, dataset_fingerprint="f" * 64)


def test_config_fingerprint_roundtrip():
    config = dataset_config(seed=4)
    fingerprint = synthetic_data_config_fingerprint(config)
    revalidated = dataset_config(seed=4, dataset_fingerprint=fingerprint)
    assert revalidated.dataset_fingerprint == fingerprint
