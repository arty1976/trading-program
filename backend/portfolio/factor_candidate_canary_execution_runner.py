"""P8R deterministic read-only canary dual-run aggregation and breach detection."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.factor_candidate_canary_contracts import assert_candidate_scoring_canary_safe
from backend.portfolio.factor_candidate_canary_models import (
    REQUIRED_ROLLBACK_METRICS,
    CandidateScoringCanaryPlanEvidence,
    CandidateScoringCanaryStatus,
    CanaryRollbackOperator,
    CanaryRollbackRule,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    AggregateRollbackRuleSummary,
    CandidateCanaryExecutionStatus,
    CandidateScoringCanaryDailyInput,
    CandidateScoringCanaryDailyObservation,
    CandidateScoringCanaryExecutionConfig,
    CandidateScoringCanaryExecutionEvidence,
    RollbackRuleEvaluationResult,
    candidate_canary_execution_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_contracts import assert_candidate_shadow_evidence_safe
from backend.portfolio.factor_candidate_shadow_models import FactorCandidateShadowEvidence
from backend.portfolio.factor_engine_validation_models import FactorEngineValidationStatus


class CandidateCanaryExecutionError(RuntimeError):
    """Raised when P8R execution evidence cannot be constructed safely."""


def run_candidate_scoring_canary_execution(
    plan: CandidateScoringCanaryPlanEvidence | None,
    daily_inputs: list[CandidateScoringCanaryDailyInput],
    config: CandidateScoringCanaryExecutionConfig,
    *,
    now: datetime,
) -> CandidateScoringCanaryExecutionEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateCanaryExecutionError("P8R_TIME_NOT_AWARE")
    reasons: list[str] = ["P8R_READ_ONLY_CANARY_NO_APPLY"]
    missing: list[str] = []
    hard_failures: list[str] = []
    observations: list[CandidateScoringCanaryDailyObservation] = []

    if plan is None:
        status = CandidateCanaryExecutionStatus.NOT_READY
        reasons.append("P8R_SOURCE_PLAN_MISSING")
        missing.append("source_plan")
    else:
        try:
            assert_candidate_scoring_canary_safe(plan)
        except Exception as exc:
            raise CandidateCanaryExecutionError("P8R_SOURCE_PLAN_UNSAFE") from exc
        if plan.plan_id != config.source_plan_id:
            hard_failures.append("P8R_PLAN_ID_MISMATCH")
        if config.expected_plan_output_fingerprint not in (None, plan.output_fingerprint):
            hard_failures.append("P8R_PLAN_FINGERPRINT_MISMATCH")
        if config.expected_policy_fingerprint not in (None, plan.policy_fingerprint):
            hard_failures.append("P8R_POLICY_FINGERPRINT_MISMATCH")
        if config.expected_adoption_id not in (None, plan.adoption_id):
            hard_failures.append("P8R_ADOPTION_ID_MISMATCH")
        if plan.status is not CandidateScoringCanaryStatus.CANARY_PLAN_READY:
            status = CandidateCanaryExecutionStatus.EXECUTION_BLOCKED
            reasons.append("P8R_SOURCE_PLAN_NOT_READY")
        elif hard_failures:
            status = CandidateCanaryExecutionStatus.FAIL
        else:
            observations, input_failures, input_missing = _daily_observations(
                plan, daily_inputs, config
            )
            hard_failures.extend(input_failures)
            missing.extend(input_missing)
            status = _execution_status(observations, config, hard_failures, reasons)

    reasons.extend(hard_failures)
    if status is CandidateCanaryExecutionStatus.CANARY_OBSERVED:
        reasons.append("P8R_CANARY_OBSERVATION_CRITERIA_MET")
    elif status is CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED:
        reasons.append("P8R_CANARY_BREACH_DETECTED")
    metrics = _aggregate(observations)
    payload = {
        "status": status.value,
        "source_plan_id": config.source_plan_id,
        "source_plan_output_fingerprint": plan.output_fingerprint if plan else None,
        "adoption_id": plan.adoption_id if plan else None,
        "policy_fingerprint": plan.policy_fingerprint if plan else None,
        "start_date": config.start_date,
        "end_date": config.end_date,
        "daily_observations": observations,
        "aggregate_rollback_rule_summary": _rule_summary(observations),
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
        "ranking_replacement_allowed": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        **metrics,
    }
    fingerprint = candidate_canary_execution_fingerprint(payload)
    if config.output_fingerprint is not None and config.output_fingerprint != fingerprint:
        raise CandidateCanaryExecutionError("P8R_OUTPUT_FINGERPRINT_MISMATCH")
    execution_id = "CSCE-" + fingerprint[:24]
    if config.execution_id is not None and config.execution_id != execution_id:
        raise CandidateCanaryExecutionError("P8R_EXECUTION_ID_MISMATCH")
    return CandidateScoringCanaryExecutionEvidence(
        execution_id=execution_id,
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _daily_observations(plan, daily_inputs, config):
    observations = []
    failures: list[str] = []
    missing: list[str] = []
    ordered = sorted(daily_inputs, key=lambda item: item.as_of_date)
    if len({item.as_of_date for item in ordered}) != len(ordered):
        failures.append("P8R_DUPLICATE_OBSERVATION_DATE")
        return observations, failures, missing
    required_rules = [rule for rule in plan.rollback_rules if rule.metric in REQUIRED_ROLLBACK_METRICS]
    if set(REQUIRED_ROLLBACK_METRICS) - {rule.metric for rule in required_rules}:
        failures.append("P8R_ROLLBACK_RULE_EVALUATION_MISSING")
    for item in ordered:
        if not (config.start_date <= item.as_of_date <= config.end_date):
            failures.append("P8R_DAILY_INPUT_OUTSIDE_WINDOW")
            continue
        try:
            source = _source_from_daily(item)
        except Exception as exc:
            message = str(exc).lower()
            failures.append(
                "P8R_NO_SUBMIT_VIOLATION"
                if any(marker in message for marker in ("unsafe", "submitted", "endpoint", "hashkey"))
                else "P8R_DAILY_INPUT_INVALID"
            )
            missing.append(f"daily_input:{item.as_of_date.isoformat()}")
            continue
        if source.as_of_date != item.as_of_date:
            failures.append("P8R_DAILY_DATE_MISMATCH")
        if source.adoption_id != plan.adoption_id:
            failures.append("P8R_ADOPTION_ID_MISMATCH")
        if source.policy_fingerprint != plan.policy_fingerprint:
            failures.append("P8R_POLICY_FINGERPRINT_MISMATCH")
        if source.status is not FactorEngineValidationStatus.SHADOW_VALIDATED:
            failures.append("P8R_DUAL_RUN_REQUIRED")
        observation = _observe(source, item, required_rules)
        observations.append(observation)
    return observations, failures, missing


def _source_from_daily(item: CandidateScoringCanaryDailyInput) -> FactorCandidateShadowEvidence:
    document = item.candidate_evidence_json or item.candidate_snapshot_json or {}
    payload = (
        document.get("factor_candidate_shadow_validation")
        or document.get("shadow_validation_evidence")
        or document
    )
    source = FactorCandidateShadowEvidence.model_validate(payload)
    assert_candidate_shadow_evidence_safe(source)
    return source


def _observe(source, daily_input, rules):
    ranks = [abs(Decimal(item.rank_delta)) for item in source.symbol_metrics if item.rank_delta is not None]
    overlap = Decimal(source.top_n_overlap) / Decimal(source.top_n) if source.top_n_overlap is not None else None
    metrics = {
        "top_n_overlap_ratio": overlap,
        "top_n_drift_ratio": Decimal("1") - overlap if overlap is not None else None,
        "max_rank_delta": max(ranks, default=None),
        "sector_shift_count": Decimal(sum(value != 0 for value in source.sector_distribution_shift.values())) if source.sector_distribution_shift is not None else None,
        "daily_churn_ratio": Decimal(source.changed_symbol_count) / Decimal(source.candidate_count) if source.changed_symbol_count is not None and source.candidate_count else None,
        "replay_parity_failed": daily_input.expected_candidate_fingerprint not in (None, source.input_fingerprint),
        "no_submit_flag_violation": False,
        "multiple_active_adoptions_detected": any("MULTIPLE_ACTIVE" in code for code in source.reason_codes),
        "operator_rejected": any("OPERATOR_REJECTED" in code or "REVIEW_REJECTED" in code for code in source.reason_codes),
    }
    results = [_evaluate(rule, metrics.get(rule.metric)) for rule in rules]
    breaches = sorted(result.reason_code for result in results if not result.passed)
    return CandidateScoringCanaryDailyObservation(
        as_of_date=daily_input.as_of_date,
        candidate_fingerprint=source.input_fingerprint,
        legacy_output_fingerprint=source.legacy_output_fingerprint,
        adopted_output_fingerprint=source.adopted_output_fingerprint,
        top_n_overlap_ratio=metrics["top_n_overlap_ratio"],
        top_n_drift_ratio=metrics["top_n_drift_ratio"],
        mean_rank_delta=_mean(ranks),
        max_rank_delta=metrics["max_rank_delta"],
        sector_shift_count=int(metrics["sector_shift_count"]) if metrics["sector_shift_count"] is not None else None,
        daily_churn_ratio=metrics["daily_churn_ratio"],
        replay_parity_passed=not metrics["replay_parity_failed"],
        rollback_rule_results=results,
        breach_detected=bool(breaches),
        breach_reason_codes=breaches,
    )


def _evaluate(rule: CanaryRollbackRule, observed):
    passed = observed is not None and not _compare(observed, rule.operator, rule.threshold)
    return RollbackRuleEvaluationResult(
        rule_id=rule.rule_id,
        metric=rule.metric,
        observed_value=observed,
        operator=rule.operator,
        threshold=rule.threshold,
        passed=passed,
        severity=rule.severity,
        action=rule.action,
        reason_code=f"P8R_{rule.rule_id.replace('-', '_')}_{'PASSED' if passed else 'BREACHED'}",
    )


def _compare(observed, operator, threshold):
    if isinstance(observed, bool) or isinstance(threshold, bool):
        return operator is not CanaryRollbackOperator.EQ or bool(observed) is bool(threshold)
    left, right = Decimal(observed), Decimal(threshold)
    if operator is CanaryRollbackOperator.LT:
        return left < right
    if operator is CanaryRollbackOperator.GT:
        return left > right
    return left == right


def _execution_status(observations, config, failures, reasons):
    replay_failures = sum(not item.replay_parity_passed for item in observations)
    if not config.require_dual_run or not config.require_daily_replay_parity or not config.require_rollback_rule_evaluation:
        failures.append("P8R_REQUIRED_EXECUTION_GUARD_DISABLED")
    if replay_failures:
        failures.append("P8R_REPLAY_PARITY_FAILED")
    if any(len(item.rollback_rule_results) < len(REQUIRED_ROLLBACK_METRICS) for item in observations):
        failures.append("P8R_ROLLBACK_RULE_EVALUATION_MISSING")
    if failures:
        return CandidateCanaryExecutionStatus.FAIL
    if len(observations) < config.min_observation_days:
        reasons.append("P8R_INSUFFICIENT_OBSERVATION_DAYS")
        return CandidateCanaryExecutionStatus.NOT_READY
    if any(item.breach_detected for item in observations):
        if not config.allow_breach:
            return CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED
        reasons.append("P8R_BREACH_ALLOWED_BY_CONFIG")
    return CandidateCanaryExecutionStatus.CANARY_OBSERVED


def _aggregate(observations):
    count = len(observations)
    breaches = sum(item.breach_detected for item in observations)
    overlaps = [item.top_n_overlap_ratio for item in observations if item.top_n_overlap_ratio is not None]
    means = [item.mean_rank_delta for item in observations if item.mean_rank_delta is not None]
    worsts = [item.max_rank_delta for item in observations if item.max_rank_delta is not None]
    churn = [item.daily_churn_ratio for item in observations if item.daily_churn_ratio is not None]
    return {
        "observation_day_count": count,
        "breach_day_count": breaches,
        "breach_day_ratio": _ratio(breaches, count),
        "replay_parity_failure_count": sum(not item.replay_parity_passed for item in observations),
        "mean_top_n_overlap_ratio": _mean(overlaps),
        "worst_top_n_overlap_ratio": min(overlaps, default=Decimal("0")),
        "mean_rank_delta": _mean(means),
        "worst_rank_delta": max(worsts, default=Decimal("0")),
        "mean_churn_ratio": _mean(churn),
        "worst_churn_ratio": max(churn, default=Decimal("0")),
    }


def _rule_summary(observations):
    grouped: dict[tuple[str, str], list[bool]] = {}
    for observation in observations:
        for result in observation.rollback_rule_results:
            grouped.setdefault((result.rule_id, result.metric), []).append(result.passed)
    return [
        AggregateRollbackRuleSummary(
            rule_id=rule_id,
            metric=metric,
            evaluation_count=len(values),
            breach_count=sum(not value for value in values),
            breach_day_ratio=_ratio(sum(not value for value in values), len(values)),
        )
        for (rule_id, metric), values in sorted(grouped.items())
    ]


def _mean(values):
    return sum(values, Decimal("0")) / Decimal(len(values)) if values else Decimal("0")


def _ratio(numerator, denominator):
    return Decimal(numerator) / Decimal(denominator) if denominator else Decimal("0")
