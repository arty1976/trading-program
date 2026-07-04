"""P8Q deterministic canary, rollback, audit, and final-gate design builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.factor_candidate_canary_models import (
    REQUIRED_APPROVAL_REQUIREMENTS,
    REQUIRED_AUDIT_REQUIREMENTS,
    REQUIRED_FINAL_SAFETY_GATE_CHECKS,
    REQUIRED_ROLLBACK_METRICS,
    CandidateScoringCanaryPlanConfig,
    CandidateScoringCanaryPlanEvidence,
    CandidateScoringCanaryStatus,
    CanaryRollbackAction,
    CanaryRollbackOperator,
    CanaryRollbackRule,
    CanaryRollbackSeverity,
    candidate_scoring_canary_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    assert_candidate_shadow_multiday_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
    CandidateShadowMultidayStatus,
)


class CandidateScoringCanaryBuildError(RuntimeError):
    """Raised when P8Q design evidence cannot be constructed safely."""


def build_candidate_scoring_canary_plan(
    source: CandidateShadowMultidayEvidence | None,
    config: CandidateScoringCanaryPlanConfig,
    *,
    now: datetime,
    rollback_rules: list[CanaryRollbackRule] | None = None,
    final_safety_gate_checks: list[str] | None = None,
    audit_requirements: list[str] | None = None,
    approval_requirements: list[str] | None = None,
    ranking_replacement_allowed: bool = False,
    target_weight_replacement_allowed: bool = False,
    order_intent_allowed: bool = False,
    paper_order_allowed: bool = False,
    oms_draft_allowed: bool = False,
    kis_path_allowed: bool = False,
) -> CandidateScoringCanaryPlanEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateScoringCanaryBuildError("P8Q_TIME_NOT_AWARE")
    if source is not None:
        try:
            assert_candidate_shadow_multiday_safe(source)
        except Exception as exc:
            raise CandidateScoringCanaryBuildError(
                "P8Q_SOURCE_FINGERPRINT_MISMATCH"
            ) from exc

    rules = sorted(
        rollback_rules if rollback_rules is not None else _rollback_rules(config),
        key=lambda item: (item.metric, item.rule_id),
    )
    gate_checks = sorted(
        set(
            final_safety_gate_checks
            if final_safety_gate_checks is not None
            else REQUIRED_FINAL_SAFETY_GATE_CHECKS
        )
    )
    audits = sorted(
        set(
            audit_requirements
            if audit_requirements is not None
            else REQUIRED_AUDIT_REQUIREMENTS
        )
    )
    approvals = sorted(
        set(
            approval_requirements
            if approval_requirements is not None
            else REQUIRED_APPROVAL_REQUIREMENTS
        )
    )
    adoption_id = (
        source.unique_adoption_ids[0]
        if source is not None and len(source.unique_adoption_ids) == 1
        else None
    )
    policy_fingerprint = (
        source.unique_policy_fingerprints[0]
        if source is not None and len(source.unique_policy_fingerprints) == 1
        else None
    )
    status, reasons, missing = _evaluate(
        source,
        config,
        rules=rules,
        gate_checks=gate_checks,
        audits=audits,
        approvals=approvals,
        adoption_id=adoption_id,
        policy_fingerprint=policy_fingerprint,
        replacement_requested=(
            ranking_replacement_allowed or target_weight_replacement_allowed
        ),
        submit_path_requested=(
            order_intent_allowed
            or paper_order_allowed
            or oms_draft_allowed
            or kis_path_allowed
        ),
    )
    payload = {
        "status": status.value,
        "source_aggregation_id": config.source_aggregation_id,
        "source_status": source.status.value if source is not None else None,
        "source_output_fingerprint": (
            source.output_fingerprint if source is not None else None
        ),
        "adoption_id": adoption_id,
        "policy_fingerprint": policy_fingerprint,
        "canary_mode": config.canary_mode.value,
        "canary_start_date": config.canary_start_date,
        "canary_end_date": config.canary_end_date,
        "min_canary_days": config.min_canary_days,
        "planned_dual_run_enabled": config.require_dual_run,
        "ranking_replacement_allowed": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_rules": rules,
        "final_safety_gate_checks": gate_checks,
        "audit_requirements": audits,
        "approval_requirements": approvals,
        "reason_codes": sorted(set(reasons)),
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
    }
    fingerprint = candidate_scoring_canary_fingerprint(payload)
    if config.output_fingerprint is not None and config.output_fingerprint != fingerprint:
        raise CandidateScoringCanaryBuildError("P8Q_OUTPUT_FINGERPRINT_MISMATCH")
    plan_id = "CSCP-" + fingerprint[:24]
    if config.plan_id is not None and config.plan_id != plan_id:
        raise CandidateScoringCanaryBuildError("P8Q_PLAN_ID_MISMATCH")
    return CandidateScoringCanaryPlanEvidence(
        plan_id=plan_id,
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _evaluate(
    source: CandidateShadowMultidayEvidence | None,
    config: CandidateScoringCanaryPlanConfig,
    *,
    rules: list[CanaryRollbackRule],
    gate_checks: list[str],
    audits: list[str],
    approvals: list[str],
    adoption_id: str | None,
    policy_fingerprint: str | None,
    replacement_requested: bool,
    submit_path_requested: bool,
) -> tuple[CandidateScoringCanaryStatus, list[str], list[str]]:
    reasons = ["P8Q_DESIGN_ONLY_NO_SUBMIT"]
    missing: list[str] = []
    if source is None:
        return (
            CandidateScoringCanaryStatus.NOT_READY,
            [*reasons, "P8Q_SOURCE_AGGREGATION_MISSING"],
            ["source_aggregation"],
        )

    failures: list[str] = []
    if source.aggregation_id != config.source_aggregation_id:
        failures.append("P8Q_SOURCE_AGGREGATION_ID_MISMATCH")
    if (
        config.expected_p8p_output_fingerprint is not None
        and source.output_fingerprint != config.expected_p8p_output_fingerprint
    ):
        failures.append("P8Q_SOURCE_FINGERPRINT_MISMATCH")
    if (
        config.expected_policy_fingerprint is not None
        and policy_fingerprint != config.expected_policy_fingerprint
    ):
        failures.append("P8Q_POLICY_FINGERPRINT_MISMATCH")
    if (
        config.expected_adoption_id is not None
        and adoption_id != config.expected_adoption_id
    ):
        failures.append("P8Q_ADOPTION_ID_MISMATCH")
    window_days = (config.canary_end_date - config.canary_start_date).days + 1
    if window_days < config.min_canary_days:
        failures.append("P8Q_CANARY_WINDOW_TOO_SHORT")

    audit_set = set(audits)
    if not config.require_dual_run or not {
        "legacy_candidate_output_stored",
        "adopted_shadow_output_stored",
    }.issubset(audit_set):
        failures.append("P8Q_DUAL_RUN_REQUIRED")
        missing.append("dual_run_audit_requirement")
    if (
        not config.require_daily_replay_audit
        or "daily_replay_parity_recorded" not in audit_set
    ):
        failures.append("P8Q_DAILY_REPLAY_AUDIT_REQUIRED")
        missing.append("daily_replay_audit_requirement")
    enabled_metrics = {item.metric for item in rules if item.enabled}
    missing_rules = sorted(set(REQUIRED_ROLLBACK_METRICS) - enabled_metrics)
    if not config.require_rollback_plan or missing_rules:
        failures.append("P8Q_ROLLBACK_RULES_INCOMPLETE")
        if not config.require_rollback_plan:
            missing.append("rollback_plan_requirement")
        missing.extend(f"rollback_rule:{item}" for item in missing_rules)
    if not config.require_operator_approval or not set(
        REQUIRED_APPROVAL_REQUIREMENTS
    ).issubset(approvals):
        failures.append("P8Q_OPERATOR_APPROVAL_REQUIRED")
        missing.append("operator_approval_requirement")
    missing_gates = sorted(set(REQUIRED_FINAL_SAFETY_GATE_CHECKS) - set(gate_checks))
    if not config.require_final_safety_gate or missing_gates:
        failures.append("P8Q_FINAL_SAFETY_GATE_REQUIRED")
        if not config.require_final_safety_gate:
            missing.append("final_safety_gate_requirement")
        missing.extend(f"final_gate:{item}" for item in missing_gates)
    if replacement_requested:
        failures.append("P8Q_REPLACEMENT_NOT_ALLOWED")
    if submit_path_requested:
        failures.append("P8Q_NO_SUBMIT_VIOLATION")

    if failures:
        return CandidateScoringCanaryStatus.FAIL, [*reasons, *failures], missing
    if source.status is not CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE:
        return (
            CandidateScoringCanaryStatus.DESIGN_ONLY,
            [*reasons, "P8Q_SOURCE_NOT_STAGED_CANDIDATE"],
            missing,
        )
    return (
        CandidateScoringCanaryStatus.CANARY_PLAN_READY,
        [*reasons, "P8Q_CANARY_PLAN_CRITERIA_MET"],
        missing,
    )


def _rollback_rules(
    config: CandidateScoringCanaryPlanConfig,
) -> list[CanaryRollbackRule]:
    specs = (
        (
            "CANDIDATE-COVERAGE",
            "candidate_coverage_ratio",
            CanaryRollbackOperator.GT,
            config.max_candidate_coverage_ratio,
            CanaryRollbackAction.PAUSE_CANARY,
            CanaryRollbackSeverity.WARN,
        ),
        (
            "DAILY-CHURN",
            "daily_churn_ratio",
            CanaryRollbackOperator.GT,
            config.max_daily_churn_ratio,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "MAX-RANK-DELTA",
            "max_rank_delta",
            CanaryRollbackOperator.GT,
            config.max_rank_delta,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "MULTIPLE-ACTIVE-ADOPTIONS",
            "multiple_active_adoptions_detected",
            CanaryRollbackOperator.EQ,
            True,
            CanaryRollbackAction.BLOCK_PROMOTION,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "NO-SUBMIT-VIOLATION",
            "no_submit_flag_violation",
            CanaryRollbackOperator.EQ,
            True,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "OPERATOR-REJECTED",
            "operator_rejected",
            CanaryRollbackOperator.EQ,
            True,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "REPLAY-PARITY",
            "replay_parity_failed",
            CanaryRollbackOperator.EQ,
            True,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "SECTOR-SHIFT",
            "sector_shift_count",
            CanaryRollbackOperator.GT,
            Decimal(config.max_sector_shift_count),
            CanaryRollbackAction.REQUIRE_OPERATOR_REVIEW,
            CanaryRollbackSeverity.WARN,
        ),
        (
            "TOP-N-DRIFT",
            "top_n_drift_ratio",
            CanaryRollbackOperator.GT,
            config.max_top_n_drift_ratio,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
        (
            "TOP-N-OVERLAP",
            "top_n_overlap_ratio",
            CanaryRollbackOperator.LT,
            config.min_top_n_overlap_ratio,
            CanaryRollbackAction.ROLLBACK_TO_LEGACY,
            CanaryRollbackSeverity.CRITICAL,
        ),
    )
    return [
        CanaryRollbackRule(
            rule_id=f"P8Q-RB-{name}",
            metric=metric,
            operator=operator,
            threshold=threshold,
            action=action,
            severity=severity,
            enabled=True,
        )
        for name, metric, operator, threshold, action, severity in specs
    ]
