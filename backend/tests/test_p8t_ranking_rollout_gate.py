from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_export import (
    export_stored_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as PS,
)
from backend.portfolio.factor_candidate_canary_models import CanaryRollbackSeverity
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    CandidateRankingRolloutBuildError,
    build_candidate_ranking_rollout_gate,
    make_ranking_rollout_approval,
    make_ranking_rollout_readiness_check,
    make_ranking_rollout_safety_gate_check,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    REQUIRED_APPROVAL_TYPES,
    REQUIRED_FINAL_SAFETY_GATE_CHECKS,
    REQUIRED_ROLLBACK_READINESS_CHECKS,
    CandidateRankingRolloutStatus as RS,
    RankingRolloutApprovalType,
)
from backend.tests.p8t_fixtures import (
    P8T_NOW,
    P8T_REVIEWED_AT,
    approved_review,
    breached_evidence,
    gate_config,
    legacy_only_evidence,
    observed_evidence,
    rollout_context,
    stored_execution,
)


def _gate(ctx, **kwargs):
    source = ranking_rollout_p8s_source_from_document(ctx.p8s_document)
    execution = ranking_rollout_p8r_execution_from_document(ctx.p8r_document)
    return build_candidate_ranking_rollout_gate(
        source, execution, ctx.config, now=P8T_NOW, **kwargs
    )


def _context_for(evidence, *, review=None, status=PS.CANARY_REVIEW_CANDIDATE, **config_updates):
    review = review or approved_review(evidence)
    stored = stored_execution(evidence, reviews=[review], status=status)
    return SimpleNamespace(
        p8s_document=export_stored_candidate_canary_execution_json(stored),
        p8r_document=export_candidate_canary_execution_json(evidence),
        config=gate_config(evidence, review, **config_updates),
    )


def test_happy_path_is_ranking_rollout_ready_candidate():
    evidence = _gate(rollout_context())
    assert evidence.status is RS.RANKING_ROLLOUT_READY_CANDIDATE
    assert evidence.gate_id.startswith("CRRG-")
    assert "P8T_RANKING_ROLLOUT_GATE_CRITERIA_MET" in evidence.reason_codes
    assert evidence.network_calls == 0
    assert evidence.ranking_application_allowed is False
    assert evidence.rollback_execution_allowed is False


def test_time_must_be_timezone_aware():
    from datetime import datetime

    ctx = rollout_context()
    source = ranking_rollout_p8s_source_from_document(ctx.p8s_document)
    execution = ranking_rollout_p8r_execution_from_document(ctx.p8r_document)
    with pytest.raises(CandidateRankingRolloutBuildError, match="P8T_TIME_NOT_AWARE"):
        build_candidate_ranking_rollout_gate(
            source, execution, ctx.config, now=datetime(2026, 7, 6, 10, 0)
        )


def test_missing_review_is_not_ready():
    ctx = _context_for(observed_evidence(), source_canary_review_id="CCRR-" + "a" * 24)
    evidence = _gate(ctx)
    assert evidence.status is RS.NOT_READY
    assert "P8T_SOURCE_CANARY_REVIEW_MISSING" in evidence.reason_codes
    assert "p8s_canary_review" in evidence.missing_inputs


def test_source_review_only_is_review_only():
    evidence = _gate(rollout_context(status=PS.REVIEW_ONLY))
    assert evidence.status is RS.REVIEW_ONLY
    assert "P8T_SOURCE_REVIEW_ONLY" in evidence.reason_codes


def test_source_canary_blocked_is_blocked():
    evidence = _gate(rollout_context(status=PS.CANARY_BLOCKED))
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_SOURCE_CANARY_BLOCKED" in evidence.reason_codes


def test_source_fail_is_blocked():
    evidence = _gate(rollout_context(status=PS.FAIL))
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_SOURCE_CANARY_FAILED" in evidence.reason_codes


def test_source_not_ready_is_not_ready():
    evidence = _gate(rollout_context(status=PS.NOT_READY))
    assert evidence.status is RS.NOT_READY
    assert "P8T_SOURCE_NOT_REVIEW_CANDIDATE" in evidence.reason_codes


def test_p8r_not_observed_is_blocked():
    evidence = _gate(_context_for(breached_evidence()))
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_SOURCE_CANARY_NOT_OBSERVED" in evidence.reason_codes


def test_p8s_fingerprint_mismatch_is_fail():
    evidence = _gate(rollout_context(expected_p8s_output_fingerprint="0" * 64))
    assert evidence.status is RS.FAIL
    assert "P8T_P8S_FINGERPRINT_MISMATCH" in evidence.reason_codes


def test_p8r_fingerprint_mismatch_is_fail():
    evidence = _gate(rollout_context(expected_p8r_output_fingerprint="0" * 64))
    assert evidence.status is RS.FAIL
    assert "P8T_P8R_FINGERPRINT_MISMATCH" in evidence.reason_codes


def test_policy_and_adoption_mismatch_are_fail():
    policy = _gate(rollout_context(expected_policy_fingerprint="1" * 64))
    assert policy.status is RS.FAIL
    assert "P8T_POLICY_FINGERPRINT_MISMATCH" in policy.reason_codes
    adoption = _gate(rollout_context(expected_adoption_id="FSA-" + "b" * 24))
    assert adoption.status is RS.FAIL
    assert "P8T_ADOPTION_ID_MISMATCH" in adoption.reason_codes


def test_p8q_plan_fingerprint_required_but_absent_is_fail():
    evidence = _gate(rollout_context(expected_p8q_plan_fingerprint="2" * 64))
    assert evidence.status is RS.FAIL
    assert "P8T_P8Q_PLAN_FINGERPRINT_MISMATCH" in evidence.reason_codes
    assert "p8q_plan" in evidence.missing_inputs


def test_insufficient_approved_days_is_blocked():
    evidence = _gate(rollout_context(min_approved_canary_days=20))
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_INSUFFICIENT_APPROVED_CANARY_DAYS" in evidence.reason_codes


def test_overlap_and_drift_thresholds_block():
    low_overlap = _gate(rollout_context(min_top_n_overlap_ratio="0.99"))
    assert low_overlap.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_TOP_N_OVERLAP_TOO_LOW" in low_overlap.reason_codes
    drift = _gate(rollout_context(max_top_n_drift_ratio="0.01"))
    assert drift.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_TOP_N_DRIFT_EXCEEDED" in drift.reason_codes


def test_rank_delta_and_churn_thresholds_block():
    rank = _gate(rollout_context(max_worst_rank_delta="0"))
    assert rank.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_RANK_DELTA_EXCEEDED" in rank.reason_codes
    churn = _gate(rollout_context(max_daily_churn_ratio="0"))
    assert churn.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_CHURN_EXCEEDED" in churn.reason_codes


def test_dual_operator_approval_unmet_is_not_ready():
    approvals = [
        make_ranking_rollout_approval(
            approval_type,
            satisfied=approval_type is not RankingRolloutApprovalType.SYSTEM_OWNER,
            reviewed_at=P8T_REVIEWED_AT,
        )
        for approval_type in REQUIRED_APPROVAL_TYPES
    ]
    evidence = _gate(rollout_context(), approvals=approvals)
    assert evidence.status is RS.NOT_READY
    assert "P8T_DUAL_OPERATOR_APPROVAL_REQUIRED" in evidence.reason_codes
    assert "dual_operator_approval" in evidence.missing_inputs


def test_rollback_readiness_critical_failure_is_blocked():
    checks = [
        make_ranking_rollout_readiness_check(
            name,
            passed=name != "emergency_stop_path_available",
            severity=CanaryRollbackSeverity.CRITICAL,
            reason_code=name.upper(),
        )
        for name in REQUIRED_ROLLBACK_READINESS_CHECKS
    ]
    evidence = _gate(rollout_context(), rollback_readiness_checks=checks)
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_ROLLBACK_READINESS_FAILED" in evidence.reason_codes


def test_legacy_fallback_not_ready_is_blocked():
    evidence = _gate(rollout_context(), legacy_fallback_ready=False)
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_LEGACY_FALLBACK_NOT_READY" in evidence.reason_codes


def test_final_safety_gate_failure_is_blocked():
    checks = [
        make_ranking_rollout_safety_gate_check(
            name,
            passed=name != "source_fingerprint_parity",
            reason_code=name.upper(),
        )
        for name in REQUIRED_FINAL_SAFETY_GATE_CHECKS
    ]
    evidence = _gate(rollout_context(), final_safety_gate_checks=checks)
    assert evidence.status is RS.RANKING_ROLLOUT_BLOCKED
    assert "P8T_FINAL_SAFETY_GATE_FAILED" in evidence.reason_codes


def test_ranking_application_request_is_fail():
    evidence = _gate(rollout_context(), ranking_application_allowed=True)
    assert evidence.status is RS.FAIL
    assert "P8T_RANKING_APPLICATION_NOT_ALLOWED" in evidence.reason_codes


def test_submit_path_request_is_fail():
    for kwarg in (
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "kis_path_allowed",
        "rollback_execution_allowed",
        "target_weight_replacement_allowed",
    ):
        evidence = _gate(rollout_context(), **{kwarg: True})
        assert evidence.status is RS.FAIL, kwarg
        assert "P8T_NO_SUBMIT_VIOLATION" in evidence.reason_codes


def test_legacy_only_source_execution_id_binding():
    # A legacy-only P8R evidence (no adoption) as review candidate: singleton fails.
    evidence = legacy_only_evidence()
    ctx = _context_for(evidence)
    result = _gate(ctx)
    assert result.status is RS.FAIL
    assert "P8T_ACTIVE_ADOPTION_SINGLETON_FAILED" in result.reason_codes
    assert "active_adoption" in result.missing_inputs


def test_output_fingerprint_config_mismatch_raises():
    ctx = rollout_context(output_fingerprint="0" * 64)
    with pytest.raises(
        CandidateRankingRolloutBuildError, match="P8T_OUTPUT_FINGERPRINT_MISMATCH"
    ):
        _gate(ctx)


def test_gate_id_config_mismatch_raises():
    ctx = rollout_context(gate_id="CRRG-" + "0" * 24)
    with pytest.raises(CandidateRankingRolloutBuildError, match="P8T_GATE_ID_MISMATCH"):
        _gate(ctx)
