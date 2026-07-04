from __future__ import annotations

from datetime import date

import pytest

from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryMode,
    CandidateScoringCanaryPlanConfig,
    CanaryRollbackRule,
    candidate_scoring_canary_fingerprint,
)


def test_config_defaults_are_read_only_and_twenty_days():
    config = CandidateScoringCanaryPlanConfig(
        source_aggregation_id="CSMR-" + "0" * 24,
        canary_start_date=date(2026, 8, 1),
        canary_end_date=date(2026, 8, 20),
    )
    assert config.canary_mode is CandidateScoringCanaryMode.READ_ONLY_CANARY
    assert config.min_canary_days == 20
    assert config.require_dual_run
    with pytest.raises(ValueError, match="canary_end_date"):
        CandidateScoringCanaryPlanConfig(
            source_aggregation_id="CSMR-" + "0" * 24,
            canary_start_date=date(2026, 8, 2),
            canary_end_date=date(2026, 8, 1),
        )
    with pytest.raises(ValueError):
        CandidateScoringCanaryPlanConfig(
            source_aggregation_id="CSMR-" + "0" * 24,
            canary_start_date=date(2026, 8, 1),
            canary_end_date=date(2026, 8, 20),
            canary_mode="EXECUTE_RANKING",
        )


def test_rollback_rule_must_be_enabled():
    with pytest.raises(ValueError):
        CanaryRollbackRule(
            rule_id="P8Q-RB-TEST",
            metric="metric",
            operator="==",
            threshold=True,
            action="BLOCK_PROMOTION",
            severity="CRITICAL",
            enabled=False,
        )


def test_fingerprint_excludes_plan_id_timestamp_and_output():
    payload = {"status": "NOT_READY", "source_aggregation_id": "CSMR-" + "0" * 24}
    left = candidate_scoring_canary_fingerprint(
        {**payload, "plan_id": "CSCP-" + "0" * 24, "generated_at": "a"}
    )
    right = candidate_scoring_canary_fingerprint(
        {**payload, "plan_id": "CSCP-" + "1" * 24, "generated_at": "b"}
    )
    assert left == right
