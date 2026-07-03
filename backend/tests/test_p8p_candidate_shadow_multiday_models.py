from __future__ import annotations

from datetime import date

import pytest

from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayAggregationConfig,
    candidate_shadow_multiday_fingerprint,
)


def test_config_defaults_and_closed_window_validation():
    config = CandidateShadowMultidayAggregationConfig(
        start_date=date(2026, 6, 1), end_date=date(2026, 6, 30)
    )
    assert config.min_validation_days == 20
    assert str(config.min_rollout_candidate_ratio) == "0.8"
    with pytest.raises(ValueError, match="end_date"):
        CandidateShadowMultidayAggregationConfig(
            start_date=date(2026, 6, 2), end_date=date(2026, 6, 1)
        )


def test_multiday_fingerprint_excludes_timestamp_and_identifiers():
    payload = {
        "status": "NOT_READY",
        "start_date": "2026-06-01",
        "end_date": "2026-06-02",
        "reason_codes": ["P8P_NO_SHADOW_VALIDATIONS"],
    }
    left = candidate_shadow_multiday_fingerprint(
        {**payload, "aggregation_id": "CSMR-" + "0" * 24, "generated_at": "x"}
    )
    right = candidate_shadow_multiday_fingerprint(
        {**payload, "aggregation_id": "CSMR-" + "1" * 24, "generated_at": "y"}
    )
    assert left == right
