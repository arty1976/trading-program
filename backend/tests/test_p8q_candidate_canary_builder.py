from __future__ import annotations

from datetime import date

import pytest

from backend.portfolio.factor_candidate_canary_builder import (
    build_candidate_scoring_canary_plan,
)
from backend.portfolio.factor_candidate_canary_models import (
    REQUIRED_APPROVAL_REQUIREMENTS,
    REQUIRED_AUDIT_REQUIREMENTS,
    REQUIRED_FINAL_SAFETY_GATE_CHECKS,
    REQUIRED_ROLLBACK_METRICS,
    CandidateScoringCanaryStatus,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayStatus,
)
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8q_fixtures import canary_config, canary_source, source_with_status


@pytest.mark.asyncio
async def test_staged_source_builds_ready_dual_run_plan(p8o_database):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    )
    assert evidence.status is CandidateScoringCanaryStatus.CANARY_PLAN_READY
    assert len(evidence.rollback_rules) >= 9
    assert set(REQUIRED_ROLLBACK_METRICS).issubset(
        rule.metric for rule in evidence.rollback_rules
    )
    assert set(REQUIRED_FINAL_SAFETY_GATE_CHECKS) == set(
        evidence.final_safety_gate_checks
    )
    assert evidence.planned_dual_run_enabled
    assert not evidence.ranking_replacement_allowed
    assert evidence.network_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source_status",
    [
        CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED,
        CandidateShadowMultidayStatus.REVIEW_ONLY,
        CandidateShadowMultidayStatus.NOT_READY,
        CandidateShadowMultidayStatus.FAIL,
    ],
)
async def test_non_candidate_source_is_design_only(p8o_database, source_status):
    original = await canary_source(p8o_database)
    source = source_with_status(original, source_status)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    )
    assert evidence.status is CandidateScoringCanaryStatus.DESIGN_ONLY
    assert "P8Q_SOURCE_NOT_STAGED_CANDIDATE" in evidence.reason_codes


@pytest.mark.asyncio
async def test_missing_source_is_not_ready(p8o_database):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        None, canary_config(source), now=P8O_NOW
    )
    assert evidence.status is CandidateScoringCanaryStatus.NOT_READY
    assert "P8Q_SOURCE_AGGREGATION_MISSING" in evidence.reason_codes


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("updates", "reason"),
    [
        ({"expected_p8p_output_fingerprint": "0" * 64}, "P8Q_SOURCE_FINGERPRINT_MISMATCH"),
        ({"expected_policy_fingerprint": "0" * 64}, "P8Q_POLICY_FINGERPRINT_MISMATCH"),
        ({"expected_adoption_id": "FSA-" + "0" * 24}, "P8Q_ADOPTION_ID_MISMATCH"),
        (
            {"canary_start_date": date(2026, 8, 1), "canary_end_date": date(2026, 8, 19)},
            "P8Q_CANARY_WINDOW_TOO_SHORT",
        ),
    ],
)
async def test_source_expectations_and_window_fail_closed(p8o_database, updates, reason):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source, **updates), now=P8O_NOW
    )
    assert evidence.status is CandidateScoringCanaryStatus.FAIL
    assert reason in evidence.reason_codes


@pytest.mark.asyncio
async def test_missing_design_requirements_fail_closed(p8o_database):
    source = await canary_source(p8o_database)
    config = canary_config(source)
    complete = build_candidate_scoring_canary_plan(source, config, now=P8O_NOW)
    rollback = build_candidate_scoring_canary_plan(
        source,
        config,
        now=P8O_NOW,
        rollback_rules=[
            item for item in complete.rollback_rules if item.metric != "top_n_overlap_ratio"
        ],
    )
    approval = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW, approval_requirements=[]
    )
    gate = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW, final_safety_gate_checks=[]
    )
    dual_run = build_candidate_scoring_canary_plan(
        source,
        config,
        now=P8O_NOW,
        audit_requirements=[
            item
            for item in REQUIRED_AUDIT_REQUIREMENTS
            if item != "adopted_shadow_output_stored"
        ],
    )
    assert "P8Q_ROLLBACK_RULES_INCOMPLETE" in rollback.reason_codes
    assert "P8Q_OPERATOR_APPROVAL_REQUIRED" in approval.reason_codes
    assert "P8Q_FINAL_SAFETY_GATE_REQUIRED" in gate.reason_codes
    assert "P8Q_DUAL_RUN_REQUIRED" in dual_run.reason_codes
    assert all(item.status is CandidateScoringCanaryStatus.FAIL for item in (rollback, approval, gate, dual_run))


@pytest.mark.asyncio
async def test_replacement_and_submit_requests_are_refused(p8o_database):
    source = await canary_source(p8o_database)
    config = canary_config(source)
    replacement = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW, ranking_replacement_allowed=True
    )
    target = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW, target_weight_replacement_allowed=True
    )
    submit = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW, order_intent_allowed=True, kis_path_allowed=True
    )
    assert "P8Q_REPLACEMENT_NOT_ALLOWED" in replacement.reason_codes
    assert "P8Q_REPLACEMENT_NOT_ALLOWED" in target.reason_codes
    assert "P8Q_NO_SUBMIT_VIOLATION" in submit.reason_codes
    assert not replacement.ranking_replacement_allowed
    assert not target.target_weight_replacement_allowed
    assert not submit.order_intent_allowed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flag", "reason"),
    [
        ("require_dual_run", "P8Q_DUAL_RUN_REQUIRED"),
        ("require_daily_replay_audit", "P8Q_DAILY_REPLAY_AUDIT_REQUIRED"),
        ("require_rollback_plan", "P8Q_ROLLBACK_RULES_INCOMPLETE"),
        ("require_operator_approval", "P8Q_OPERATOR_APPROVAL_REQUIRED"),
        ("require_final_safety_gate", "P8Q_FINAL_SAFETY_GATE_REQUIRED"),
    ],
)
async def test_mandatory_design_gates_cannot_be_disabled(p8o_database, flag, reason):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source,
        canary_config(source, **{flag: False}),
        now=P8O_NOW,
    )
    assert evidence.status is CandidateScoringCanaryStatus.FAIL
    assert reason in evidence.reason_codes


@pytest.mark.asyncio
async def test_output_fingerprint_is_deterministic(p8o_database):
    source = await canary_source(p8o_database)
    config = canary_config(source)
    left = build_candidate_scoring_canary_plan(source, config, now=P8O_NOW)
    right = build_candidate_scoring_canary_plan(
        source, config, now=P8O_NOW.replace(hour=18)
    )
    assert left.output_fingerprint == right.output_fingerprint
    assert left.plan_id == right.plan_id
