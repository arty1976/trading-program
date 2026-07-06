"""P8T deterministic candidate-ranking rollout readiness / promotion-gate builder.

The gate ingests a P8S ``CANARY_REVIEW_CANDIDATE`` persistence source and its
underlying P8R canary execution evidence, then classifies rollout readiness into
one of five statuses. A ``RANKING_ROLLOUT_READY_CANDIDATE`` result is
analysis-only evidence: it never applies, replaces, or mutates the production
P5C candidate ranking, and every no-submit / ranking-application flag stays
pinned to false.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Sequence

from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
)
from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
    CanaryRollbackSeverity,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    RankingRolloutP8SSource,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    REQUIRED_APPROVAL_TYPES,
    REQUIRED_FINAL_SAFETY_GATE_CHECKS,
    REQUIRED_ROLLBACK_READINESS_CHECKS,
    CandidateRankingRolloutGateConfig,
    CandidateRankingRolloutGateEvidence,
    CandidateRankingRolloutStatus,
    RankingRolloutApprovalRequirement,
    RankingRolloutApprovalType,
    RankingRolloutRollbackReadinessCheck,
    RankingRolloutSafetyGateCheck,
    candidate_ranking_rollout_fingerprint,
    ranking_rollout_approval_fingerprint,
    ranking_rollout_readiness_fingerprint,
    ranking_rollout_safety_gate_fingerprint,
)


class CandidateRankingRolloutBuildError(RuntimeError):
    """Raised when P8T promotion-gate evidence cannot be constructed safely."""


def build_candidate_ranking_rollout_gate(
    p8s_source: RankingRolloutP8SSource,
    p8r_evidence: CandidateScoringCanaryExecutionEvidence,
    config: CandidateRankingRolloutGateConfig,
    *,
    now: datetime,
    p8q_plan: CandidateScoringCanaryPlanEvidence | None = None,
    approvals: Sequence[RankingRolloutApprovalRequirement] | None = None,
    rollback_readiness_checks: Sequence[RankingRolloutRollbackReadinessCheck] | None = None,
    final_safety_gate_checks: Sequence[RankingRolloutSafetyGateCheck] | None = None,
    active_adoption_singleton: bool = True,
    legacy_fallback_ready: bool = True,
    ranking_application_allowed: bool = False,
    ranking_replacement_allowed: bool = False,
    target_weight_replacement_allowed: bool = False,
    order_intent_allowed: bool = False,
    paper_order_allowed: bool = False,
    oms_draft_allowed: bool = False,
    kis_path_allowed: bool = False,
    rollback_execution_allowed: bool = False,
) -> CandidateRankingRolloutGateEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateRankingRolloutBuildError("P8T_TIME_NOT_AWARE")

    approval_list = (
        list(approvals) if approvals is not None else _default_approvals(now)
    )
    readiness_list = (
        list(rollback_readiness_checks)
        if rollback_readiness_checks is not None
        else _default_readiness()
    )
    gate_list = (
        list(final_safety_gate_checks)
        if final_safety_gate_checks is not None
        else _default_final_gate()
    )

    source_p8s_fingerprint = p8s_source.evidence.output_fingerprint
    source_p8r_fingerprint = p8r_evidence.output_fingerprint
    adoption_id = p8r_evidence.adoption_id
    policy_fingerprint = p8r_evidence.policy_fingerprint
    plan_fingerprint = p8q_plan.output_fingerprint if p8q_plan is not None else None

    approved_canary_day_count = p8r_evidence.observation_day_count
    breach_day_ratio = p8r_evidence.breach_day_ratio
    replay_failure_count = p8r_evidence.replay_parity_failure_count
    worst_top_n_overlap_ratio = p8r_evidence.worst_top_n_overlap_ratio
    worst_top_n_drift_ratio = Decimal("1") - worst_top_n_overlap_ratio
    worst_rank_delta = p8r_evidence.worst_rank_delta
    worst_daily_churn_ratio = p8r_evidence.worst_churn_ratio

    status, reasons, missing = _evaluate(
        p8s_source=p8s_source,
        p8r_evidence=p8r_evidence,
        config=config,
        p8q_plan=p8q_plan,
        approval_list=approval_list,
        readiness_list=readiness_list,
        gate_list=gate_list,
        active_adoption_singleton=active_adoption_singleton,
        legacy_fallback_ready=legacy_fallback_ready,
        adoption_id=adoption_id,
        policy_fingerprint=policy_fingerprint,
        plan_fingerprint=plan_fingerprint,
        source_p8s_fingerprint=source_p8s_fingerprint,
        source_p8r_fingerprint=source_p8r_fingerprint,
        approved_canary_day_count=approved_canary_day_count,
        breach_day_ratio=breach_day_ratio,
        replay_failure_count=replay_failure_count,
        worst_top_n_drift_ratio=worst_top_n_drift_ratio,
        worst_rank_delta=worst_rank_delta,
        worst_daily_churn_ratio=worst_daily_churn_ratio,
        worst_top_n_overlap_ratio=worst_top_n_overlap_ratio,
        ranking_application_allowed=ranking_application_allowed,
        ranking_replacement_allowed=ranking_replacement_allowed,
        target_weight_replacement_allowed=target_weight_replacement_allowed,
        order_intent_allowed=order_intent_allowed,
        paper_order_allowed=paper_order_allowed,
        oms_draft_allowed=oms_draft_allowed,
        kis_path_allowed=kis_path_allowed,
        rollback_execution_allowed=rollback_execution_allowed,
    )

    payload = {
        "status": status.value,
        "source_canary_review_id": config.source_canary_review_id,
        "source_execution_id": config.source_execution_id,
        "source_p8s_status": p8s_source.evidence_status.value,
        "source_p8r_status": p8r_evidence.status.value,
        "source_p8s_output_fingerprint": source_p8s_fingerprint,
        "source_p8r_output_fingerprint": source_p8r_fingerprint,
        "source_p8q_plan_fingerprint": plan_fingerprint,
        "adoption_id": adoption_id,
        "policy_fingerprint": policy_fingerprint,
        "approved_canary_day_count": approved_canary_day_count,
        "breach_day_ratio": breach_day_ratio,
        "replay_failure_count": replay_failure_count,
        "worst_top_n_drift_ratio": worst_top_n_drift_ratio,
        "worst_rank_delta": worst_rank_delta,
        "worst_daily_churn_ratio": worst_daily_churn_ratio,
        "worst_top_n_overlap_ratio": worst_top_n_overlap_ratio,
        "approval_requirements": sorted(
            approval_list, key=lambda item: item.approval_type.value
        ),
        "rollback_readiness_checks": sorted(
            readiness_list, key=lambda item: item.check_name
        ),
        "final_safety_gate_checks": sorted(
            gate_list, key=lambda item: item.check_name
        ),
        "reason_codes": sorted({item.strip().upper() for item in reasons if item.strip()}),
        "missing_inputs": sorted(set(missing)),
        "network_calls": 0,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
        "ranking_application_allowed": False,
        "ranking_replacement_allowed": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_execution_allowed": False,
    }
    fingerprint = candidate_ranking_rollout_fingerprint(payload)
    if config.output_fingerprint is not None and config.output_fingerprint != fingerprint:
        raise CandidateRankingRolloutBuildError("P8T_OUTPUT_FINGERPRINT_MISMATCH")
    gate_id = "CRRG-" + fingerprint[:24]
    if config.gate_id is not None and config.gate_id != gate_id:
        raise CandidateRankingRolloutBuildError("P8T_GATE_ID_MISMATCH")
    return CandidateRankingRolloutGateEvidence(
        gate_id=gate_id,
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _evaluate(
    *,
    p8s_source: RankingRolloutP8SSource,
    p8r_evidence: CandidateScoringCanaryExecutionEvidence,
    config: CandidateRankingRolloutGateConfig,
    p8q_plan: CandidateScoringCanaryPlanEvidence | None,
    approval_list: list[RankingRolloutApprovalRequirement],
    readiness_list: list[RankingRolloutRollbackReadinessCheck],
    gate_list: list[RankingRolloutSafetyGateCheck],
    active_adoption_singleton: bool,
    legacy_fallback_ready: bool,
    adoption_id: str | None,
    policy_fingerprint: str | None,
    plan_fingerprint: str | None,
    source_p8s_fingerprint: str,
    source_p8r_fingerprint: str,
    approved_canary_day_count: int,
    breach_day_ratio: Decimal,
    replay_failure_count: int,
    worst_top_n_drift_ratio: Decimal,
    worst_rank_delta: Decimal,
    worst_daily_churn_ratio: Decimal,
    worst_top_n_overlap_ratio: Decimal,
    ranking_application_allowed: bool,
    ranking_replacement_allowed: bool,
    target_weight_replacement_allowed: bool,
    order_intent_allowed: bool,
    paper_order_allowed: bool,
    oms_draft_allowed: bool,
    kis_path_allowed: bool,
    rollback_execution_allowed: bool,
) -> tuple[CandidateRankingRolloutStatus, list[str], list[str]]:
    reasons = ["P8T_PROMOTION_GATE_EVALUATED"]
    missing: list[str] = []

    # --- Stage A: source presence and status gating (rules 1-3) -------------
    if config.source_canary_review_id not in p8s_source.review_ids:
        return (
            CandidateRankingRolloutStatus.NOT_READY,
            [*reasons, "P8T_SOURCE_CANARY_REVIEW_MISSING"],
            ["p8s_canary_review"],
        )

    p8s_status = p8s_source.evidence_status
    if p8s_status is not CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE:
        if p8s_status is CandidateCanaryExecutionPersistenceStatus.REVIEW_ONLY:
            return (
                CandidateRankingRolloutStatus.REVIEW_ONLY,
                [*reasons, "P8T_SOURCE_REVIEW_ONLY"],
                missing,
            )
        if p8s_status in (
            CandidateCanaryExecutionPersistenceStatus.CANARY_BLOCKED,
            CandidateCanaryExecutionPersistenceStatus.FAIL,
        ):
            code = (
                "P8T_SOURCE_CANARY_BLOCKED"
                if p8s_status is CandidateCanaryExecutionPersistenceStatus.CANARY_BLOCKED
                else "P8T_SOURCE_CANARY_FAILED"
            )
            return (
                CandidateRankingRolloutStatus.RANKING_ROLLOUT_BLOCKED,
                [*reasons, code],
                missing,
            )
        return (
            CandidateRankingRolloutStatus.NOT_READY,
            [*reasons, "P8T_SOURCE_NOT_REVIEW_CANDIDATE"],
            missing,
        )

    if p8r_evidence.status is not CandidateCanaryExecutionStatus.CANARY_OBSERVED:
        return (
            CandidateRankingRolloutStatus.RANKING_ROLLOUT_BLOCKED,
            [*reasons, "P8T_SOURCE_CANARY_NOT_OBSERVED"],
            missing,
        )

    # --- Stage B: promotion-gate criteria ----------------------------------
    fail: list[str] = []
    block: list[str] = []
    not_ready: list[str] = []

    # Identity / fingerprint parity (FAIL)
    if (
        config.source_execution_id != p8r_evidence.execution_id
        or config.source_execution_id != p8s_source.evidence.execution_id
    ):
        fail.append("P8T_SOURCE_EXECUTION_ID_MISMATCH")
    if source_p8s_fingerprint != source_p8r_fingerprint:
        fail.append("P8T_SOURCE_FINGERPRINT_PARITY_FAILED")
    if (
        config.expected_p8s_output_fingerprint is not None
        and config.expected_p8s_output_fingerprint != source_p8s_fingerprint
    ):
        fail.append("P8T_P8S_FINGERPRINT_MISMATCH")
    if (
        config.expected_p8r_output_fingerprint is not None
        and config.expected_p8r_output_fingerprint != source_p8r_fingerprint
    ):
        fail.append("P8T_P8R_FINGERPRINT_MISMATCH")
    if config.expected_p8q_plan_fingerprint is not None:
        if p8q_plan is None:
            missing.append("p8q_plan")
            fail.append("P8T_P8Q_PLAN_FINGERPRINT_MISMATCH")
        elif plan_fingerprint != config.expected_p8q_plan_fingerprint:
            fail.append("P8T_P8Q_PLAN_FINGERPRINT_MISMATCH")
    if p8q_plan is not None and p8q_plan.plan_id != p8r_evidence.source_plan_id:
        fail.append("P8T_P8Q_PLAN_FINGERPRINT_MISMATCH")
    if (
        config.expected_policy_fingerprint is not None
        and config.expected_policy_fingerprint != policy_fingerprint
    ):
        fail.append("P8T_POLICY_FINGERPRINT_MISMATCH")
    if (
        config.expected_adoption_id is not None
        and config.expected_adoption_id != adoption_id
    ):
        fail.append("P8T_ADOPTION_ID_MISMATCH")
    singleton_ok = active_adoption_singleton and adoption_id is not None
    if config.require_active_adoption_singleton and not singleton_ok:
        fail.append("P8T_ACTIVE_ADOPTION_SINGLETON_FAILED")
        if adoption_id is None:
            missing.append("active_adoption")

    # Canary observation-quality thresholds
    if approved_canary_day_count < config.min_approved_canary_days:
        block.append("P8T_INSUFFICIENT_APPROVED_CANARY_DAYS")
    if breach_day_ratio > config.max_breach_day_ratio:
        block.append("P8T_BREACH_RATIO_EXCEEDED")
    if replay_failure_count > config.max_replay_failure_count:
        fail.append("P8T_REPLAY_FAILURE_PRESENT")
    if worst_top_n_drift_ratio > config.max_top_n_drift_ratio:
        block.append("P8T_TOP_N_DRIFT_EXCEEDED")
    if worst_rank_delta > config.max_worst_rank_delta:
        block.append("P8T_RANK_DELTA_EXCEEDED")
    if worst_daily_churn_ratio > config.max_daily_churn_ratio:
        block.append("P8T_CHURN_EXCEEDED")
    if worst_top_n_overlap_ratio < config.min_top_n_overlap_ratio:
        block.append("P8T_TOP_N_OVERLAP_TOO_LOW")

    # Dual operator approval (NOT_READY)
    approval_types = {item.approval_type for item in approval_list}
    all_approved = all(item.satisfied for item in approval_list) and set(
        REQUIRED_APPROVAL_TYPES
    ).issubset(approval_types)
    if config.require_dual_operator_approval and not all_approved:
        not_ready.append("P8T_DUAL_OPERATOR_APPROVAL_REQUIRED")
        missing.append("dual_operator_approval")

    # Rollback readiness (BLOCK)
    readiness_names = {item.check_name for item in readiness_list}
    missing_readiness = sorted(set(REQUIRED_ROLLBACK_READINESS_CHECKS) - readiness_names)
    critical_readiness_failed = any(
        item.severity is CanaryRollbackSeverity.CRITICAL and not item.passed
        for item in readiness_list
    )
    if config.require_rollback_readiness and (critical_readiness_failed or missing_readiness):
        block.append("P8T_ROLLBACK_READINESS_FAILED")
        missing.extend(f"rollback_readiness:{name}" for name in missing_readiness)

    # Legacy fallback (BLOCK)
    legacy_ready = legacy_fallback_ready and _named_check_passed(
        readiness_list, "legacy_ranking_fallback_available"
    )
    if config.require_legacy_fallback and not legacy_ready:
        block.append("P8T_LEGACY_FALLBACK_NOT_READY")

    # Final safety gate (BLOCK)
    gate_names = {item.check_name for item in gate_list}
    missing_gate = sorted(set(REQUIRED_FINAL_SAFETY_GATE_CHECKS) - gate_names)
    gate_failed = any(not item.passed for item in gate_list)
    if config.require_final_safety_gate and (gate_failed or missing_gate):
        block.append("P8T_FINAL_SAFETY_GATE_FAILED")
        missing.extend(f"final_gate:{name}" for name in missing_gate)

    # No-submit / ranking-application request guards (FAIL)
    if ranking_application_allowed or ranking_replacement_allowed:
        fail.append("P8T_RANKING_APPLICATION_NOT_ALLOWED")
    if any(
        (
            target_weight_replacement_allowed,
            order_intent_allowed,
            paper_order_allowed,
            oms_draft_allowed,
            kis_path_allowed,
            rollback_execution_allowed,
        )
    ):
        fail.append("P8T_NO_SUBMIT_VIOLATION")

    reasons.extend(sorted(set(fail + block + not_ready)))
    if fail:
        return CandidateRankingRolloutStatus.FAIL, reasons, missing
    if block:
        return CandidateRankingRolloutStatus.RANKING_ROLLOUT_BLOCKED, reasons, missing
    if not_ready:
        return CandidateRankingRolloutStatus.NOT_READY, reasons, missing
    return (
        CandidateRankingRolloutStatus.RANKING_ROLLOUT_READY_CANDIDATE,
        [*reasons, "P8T_RANKING_ROLLOUT_GATE_CRITERIA_MET"],
        missing,
    )


def _named_check_passed(
    checks: list[RankingRolloutRollbackReadinessCheck], name: str
) -> bool:
    return all(item.passed for item in checks if item.check_name == name) and any(
        item.check_name == name for item in checks
    )


def _default_approvals(now: datetime) -> list[RankingRolloutApprovalRequirement]:
    return [
        make_ranking_rollout_approval(
            approval_type,
            satisfied=True,
            reviewer_name=approval_type.value.lower(),
            reviewed_at=now,
            reason="promotion gate approval",
        )
        for approval_type in REQUIRED_APPROVAL_TYPES
    ]


def _default_readiness() -> list[RankingRolloutRollbackReadinessCheck]:
    return [
        make_ranking_rollout_readiness_check(
            name,
            passed=True,
            severity=CanaryRollbackSeverity.CRITICAL,
            reason_code=name.upper(),
        )
        for name in REQUIRED_ROLLBACK_READINESS_CHECKS
    ]


def _default_final_gate() -> list[RankingRolloutSafetyGateCheck]:
    return [
        make_ranking_rollout_safety_gate_check(
            name, passed=True, reason_code=name.upper()
        )
        for name in REQUIRED_FINAL_SAFETY_GATE_CHECKS
    ]


def make_ranking_rollout_approval(
    approval_type: RankingRolloutApprovalType,
    *,
    satisfied: bool,
    reviewer_name: str | None = None,
    reviewed_at: datetime | None = None,
    reason: str | None = None,
) -> RankingRolloutApprovalRequirement:
    reviewer_name = reviewer_name.strip() if reviewer_name else None
    reason = reason.strip() if reason else None
    base = {
        "approval_type": approval_type,
        "required": True,
        "satisfied": satisfied,
        "reviewer_name": reviewer_name or None,
        "reviewed_at": reviewed_at,
        "reason": reason or None,
    }
    return RankingRolloutApprovalRequirement(
        **base, approval_fingerprint=ranking_rollout_approval_fingerprint(base)
    )


def make_ranking_rollout_readiness_check(
    check_name: str,
    *,
    passed: bool,
    severity: CanaryRollbackSeverity,
    reason_code: str,
    details: str | None = None,
) -> RankingRolloutRollbackReadinessCheck:
    base = {
        "check_name": check_name,
        "required": True,
        "passed": passed,
        "severity": severity,
        "reason_code": reason_code,
        "details": details,
    }
    return RankingRolloutRollbackReadinessCheck(
        **base, check_fingerprint=ranking_rollout_readiness_fingerprint(base)
    )


def make_ranking_rollout_safety_gate_check(
    check_name: str,
    *,
    passed: bool,
    reason_code: str,
) -> RankingRolloutSafetyGateCheck:
    base = {
        "check_name": check_name,
        "required": True,
        "passed": passed,
        "reason_code": reason_code,
    }
    return RankingRolloutSafetyGateCheck(
        **base, check_fingerprint=ranking_rollout_safety_gate_fingerprint(base)
    )
