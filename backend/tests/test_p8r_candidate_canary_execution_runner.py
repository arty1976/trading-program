from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
    candidate_scoring_canary_fingerprint,
)
from backend.portfolio.factor_candidate_canary_execution_models import CandidateCanaryExecutionStatus
from backend.portfolio.factor_candidate_canary_execution_runner import run_candidate_scoring_canary_execution
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8r_execution_fixtures import execution_context


def _plan_update(plan, **updates):
    payload = plan.model_dump(mode="python")
    payload.update(updates)
    for key in ("plan_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    fingerprint = candidate_scoring_canary_fingerprint(payload)
    return CandidateScoringCanaryPlanEvidence(
        plan_id="CSCP-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=plan.generated_at,
        **payload,
    )


@pytest.mark.asyncio
async def test_ready_plan_and_normal_days_are_observed(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    assert evidence.status is CandidateCanaryExecutionStatus.CANARY_OBSERVED
    assert evidence.observation_day_count == 2
    assert evidence.replay_parity_failure_count == 0
    assert not evidence.ranking_replacement_allowed


@pytest.mark.asyncio
async def test_missing_plan_and_insufficient_days(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    missing = run_candidate_scoring_canary_execution(None, days, config, now=P8O_NOW)
    short = run_candidate_scoring_canary_execution(
        plan,
        days[:1],
        config.model_copy(update={"min_observation_days": 2}),
        now=P8O_NOW,
    )
    assert missing.status is CandidateCanaryExecutionStatus.NOT_READY
    assert short.status is CandidateCanaryExecutionStatus.NOT_READY


@pytest.mark.asyncio
async def test_design_only_source_is_execution_blocked(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    blocked_plan = _plan_update(plan, status="DESIGN_ONLY", reason_codes=["P8Q_TEST_DESIGN_ONLY"])
    evidence = run_candidate_scoring_canary_execution(
        blocked_plan,
        days,
        config.model_copy(update={"source_plan_id": blocked_plan.plan_id}),
        now=P8O_NOW,
    )
    assert evidence.status is CandidateCanaryExecutionStatus.EXECUTION_BLOCKED
    assert "P8R_SOURCE_PLAN_NOT_READY" in evidence.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("expected_plan_output_fingerprint", "0" * 64, "P8R_PLAN_FINGERPRINT_MISMATCH"),
        ("expected_policy_fingerprint", "0" * 64, "P8R_POLICY_FINGERPRINT_MISMATCH"),
        ("expected_adoption_id", "FSA-" + "0" * 24, "P8R_ADOPTION_ID_MISMATCH"),
    ],
)
async def test_lineage_expectations_fail_closed(p8o_database, field, value, reason):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(
        plan, days, config.model_copy(update={field: value}), now=P8O_NOW
    )
    assert evidence.status is CandidateCanaryExecutionStatus.FAIL
    assert reason in evidence.reason_codes


@pytest.mark.asyncio
async def test_replay_failure_is_fail(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    days[0] = days[0].model_copy(update={"expected_candidate_fingerprint": "0" * 64})
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    assert evidence.status is CandidateCanaryExecutionStatus.FAIL
    assert "P8R_REPLAY_PARITY_FAILED" in evidence.reason_codes


@pytest.mark.asyncio
async def test_missing_required_rollback_rule_is_fail(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    incomplete = _plan_update(
        plan,
        rollback_rules=[
            item for item in plan.rollback_rules if item.metric != "top_n_overlap_ratio"
        ],
    )
    evidence = run_candidate_scoring_canary_execution(
        incomplete,
        days,
        config.model_copy(
            update={
                "source_plan_id": incomplete.plan_id,
                "expected_plan_output_fingerprint": incomplete.output_fingerprint,
            }
        ),
        now=P8O_NOW,
    )
    assert evidence.status is CandidateCanaryExecutionStatus.FAIL
    assert "P8R_ROLLBACK_RULE_EVALUATION_MISSING" in evidence.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "plan_updates",
    [
        {"min_top_n_overlap_ratio": "1"},
        {"max_top_n_drift_ratio": "0"},
        {"max_rank_delta": "0"},
        {"max_sector_shift_count": 0},
        {"max_daily_churn_ratio": "0"},
    ],
)
async def test_daily_drift_breaches_are_detected(p8o_database, plan_updates):
    plan, days, config = await execution_context(p8o_database, plan_updates=plan_updates)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    assert evidence.status is CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED
    assert evidence.breach_day_count > 0


@pytest.mark.asyncio
async def test_deterministic_output_fingerprint(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    left = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    right = run_candidate_scoring_canary_execution(plan, list(reversed(days)), config, now=P8O_NOW.replace(hour=19))
    assert left.output_fingerprint == right.output_fingerprint
