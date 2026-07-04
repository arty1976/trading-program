from __future__ import annotations

from datetime import date

import pytest

from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryDailyInput,
    CandidateScoringCanaryExecutionConfig,
    candidate_canary_execution_fingerprint,
)


def test_execution_config_defaults_and_window():
    config = CandidateScoringCanaryExecutionConfig(
        source_plan_id="CSCP-" + "0" * 24,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 20),
    )
    assert config.min_observation_days == 20
    assert config.require_daily_replay_parity
    with pytest.raises(ValueError):
        CandidateScoringCanaryExecutionConfig(
            source_plan_id="CSCP-" + "0" * 24,
            start_date=date(2026, 7, 2),
            end_date=date(2026, 7, 1),
        )


def test_daily_input_requires_exactly_one_source():
    with pytest.raises(ValueError):
        CandidateScoringCanaryDailyInput(as_of_date=date(2026, 7, 1))


def test_fingerprint_excludes_id_and_timestamp():
    payload = {"status": "NOT_READY", "source_plan_id": "CSCP-" + "0" * 24}
    assert candidate_canary_execution_fingerprint({**payload, "execution_id": "CSCE-" + "0" * 24, "generated_at": "a"}) == candidate_canary_execution_fingerprint({**payload, "execution_id": "CSCE-" + "1" * 24, "generated_at": "b"})
