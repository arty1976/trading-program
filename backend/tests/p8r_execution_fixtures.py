from __future__ import annotations

from backend.portfolio.factor_candidate_canary_builder import build_candidate_scoring_canary_plan
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryDailyInput,
    CandidateScoringCanaryExecutionConfig,
)
from backend.portfolio.factor_candidate_shadow_contracts import export_candidate_shadow_json
from backend.portfolio.factor_candidate_shadow_multiday_aggregator import build_candidate_shadow_multiday_evidence
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import clone_shadow_evidence, permissive_multiday_config, stored_window
from backend.tests.p8q_fixtures import canary_config


async def execution_context(database, *, plan_updates=None, day_count=2):
    async with database["factory"]() as session:
        base = await shadow_evidence(session)
    days = [clone_shadow_evidence(base, index=index) for index in range(day_count)]
    aggregation = build_candidate_shadow_multiday_evidence(
        stored_window(base, day_count),
        permissive_multiday_config(base, count=day_count),
        now=P8O_NOW,
    )
    updates = {
        "canary_start_date": days[0].as_of_date,
        "canary_end_date": days[-1].as_of_date,
        "min_canary_days": day_count,
        "max_candidate_coverage_ratio": "1",
        "max_top_n_drift_ratio": "1",
        "max_rank_delta": "999",
        "max_sector_shift_count": 999,
        "max_daily_churn_ratio": "1",
        "min_top_n_overlap_ratio": "0",
    }
    updates.update(plan_updates or {})
    plan = build_candidate_scoring_canary_plan(
        aggregation, canary_config(aggregation, **updates), now=P8O_NOW
    )
    daily_inputs = [
        CandidateScoringCanaryDailyInput(
            as_of_date=day.as_of_date,
            candidate_evidence_json=export_candidate_shadow_json(day),
            expected_candidate_fingerprint=day.input_fingerprint,
        )
        for day in days
    ]
    config = CandidateScoringCanaryExecutionConfig(
        source_plan_id=plan.plan_id,
        expected_plan_output_fingerprint=plan.output_fingerprint,
        expected_policy_fingerprint=plan.policy_fingerprint,
        expected_adoption_id=plan.adoption_id,
        start_date=days[0].as_of_date,
        end_date=days[-1].as_of_date,
        min_observation_days=day_count,
    )
    return plan, daily_inputs, config
