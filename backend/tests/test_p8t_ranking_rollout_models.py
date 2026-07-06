from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_canary_models import CanaryRollbackSeverity
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    make_ranking_rollout_approval,
    make_ranking_rollout_readiness_check,
    make_ranking_rollout_safety_gate_check,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CANDIDATE_RANKING_ROLLOUT_SCHEMA_VERSION,
    REQUIRED_APPROVAL_TYPES,
    REQUIRED_FINAL_SAFETY_GATE_CHECKS,
    REQUIRED_ROLLBACK_READINESS_CHECKS,
    CandidateRankingRolloutGateConfig,
    RankingRolloutApprovalType,
    candidate_ranking_rollout_fingerprint,
)
from backend.tests.p8t_fixtures import P8T_NOW, P8T_REVIEWED_AT, rollout_context


def _built():
    from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
        ranking_rollout_p8r_execution_from_document,
        ranking_rollout_p8s_source_from_document,
    )
    from backend.portfolio.factor_candidate_ranking_rollout_gate import (
        build_candidate_ranking_rollout_gate,
    )

    ctx = rollout_context()
    return build_candidate_ranking_rollout_gate(
        ranking_rollout_p8s_source_from_document(ctx.p8s_document),
        ranking_rollout_p8r_execution_from_document(ctx.p8r_document),
        ctx.config,
        now=P8T_NOW,
    )


def test_schema_version_constant():
    assert CANDIDATE_RANKING_ROLLOUT_SCHEMA_VERSION == "p8t.v1"


def test_required_check_names_are_frozen_tuples():
    assert isinstance(REQUIRED_ROLLBACK_READINESS_CHECKS, tuple)
    assert isinstance(REQUIRED_FINAL_SAFETY_GATE_CHECKS, tuple)
    assert len(REQUIRED_ROLLBACK_READINESS_CHECKS) == 10
    assert len(REQUIRED_FINAL_SAFETY_GATE_CHECKS) == 12
    assert REQUIRED_APPROVAL_TYPES == (
        RankingRolloutApprovalType.PRIMARY_OPERATOR,
        RankingRolloutApprovalType.RISK_OPERATOR,
        RankingRolloutApprovalType.SYSTEM_OWNER,
    )


def test_config_defaults():
    config = CandidateRankingRolloutGateConfig(
        source_canary_review_id="CCRR-" + "a" * 24,
        source_execution_id="CSCE-" + "b" * 24,
    )
    assert config.min_approved_canary_days == 20
    assert config.max_breach_day_ratio == 0
    assert config.max_replay_failure_count == 0
    assert config.require_dual_operator_approval is True


def test_config_rejects_unknown_field():
    with pytest.raises(ValidationError):
        CandidateRankingRolloutGateConfig(
            source_canary_review_id="CCRR-" + "a" * 24,
            source_execution_id="CSCE-" + "b" * 24,
            surprise=True,
        )


def test_config_rejects_bad_id_pattern():
    with pytest.raises(ValidationError):
        CandidateRankingRolloutGateConfig(
            source_canary_review_id="BADID",
            source_execution_id="CSCE-" + "b" * 24,
        )


def test_evidence_id_binds_to_fingerprint():
    evidence = _built()
    assert evidence.gate_id == "CRRG-" + evidence.output_fingerprint[:24]
    assert candidate_ranking_rollout_fingerprint(evidence) == evidence.output_fingerprint
    assert evidence.schema_version == "p8t.v1"


def test_evidence_no_submit_flags_pinned_false():
    evidence = _built()
    for field in (
        "ranking_application_allowed",
        "ranking_replacement_allowed",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "rollback_execution_allowed",
        "submitted",
        "order_submission_allowed",
    ):
        assert getattr(evidence, field) is False, field
    assert evidence.network_calls == 0


def test_evidence_reason_codes_are_normalized_sorted_unique():
    evidence = _built()
    codes = evidence.reason_codes
    assert codes == sorted(codes)
    assert len(codes) == len(set(codes))
    assert all(code == code.strip().upper() for code in codes)


def test_evidence_tamper_fingerprint_rejected():
    evidence = _built()
    payload = evidence.model_dump(mode="python")
    payload["approved_canary_day_count"] += 1
    with pytest.raises(ValidationError):
        type(evidence).model_validate(payload)


def test_approval_fingerprint_validator():
    approval = make_ranking_rollout_approval(
        RankingRolloutApprovalType.RISK_OPERATOR,
        satisfied=True,
        reviewer_name="risk",
        reviewed_at=P8T_REVIEWED_AT,
    )
    tampered = approval.model_dump(mode="python")
    tampered["satisfied"] = False
    with pytest.raises(ValidationError):
        type(approval).model_validate(tampered)


def test_approval_requires_aware_datetime():
    from datetime import datetime

    with pytest.raises(ValueError):
        make_ranking_rollout_approval(
            RankingRolloutApprovalType.RISK_OPERATOR,
            satisfied=True,
            reviewed_at=datetime(2026, 7, 5, 12, 0),
        )


def test_readiness_and_gate_check_fingerprints():
    readiness = make_ranking_rollout_readiness_check(
        "emergency_stop_path_available",
        passed=True,
        severity=CanaryRollbackSeverity.CRITICAL,
        reason_code="OK",
    )
    tampered = readiness.model_dump(mode="python")
    tampered["passed"] = False
    with pytest.raises(ValidationError):
        type(readiness).model_validate(tampered)

    gate = make_ranking_rollout_safety_gate_check(
        "source_fingerprint_parity", passed=True, reason_code="OK"
    )
    tampered_gate = gate.model_dump(mode="python")
    tampered_gate["passed"] = False
    with pytest.raises(ValidationError):
        type(gate).model_validate(tampered_gate)
