"""P8S fixtures: real P8R runner evidence plus synthetic execution evidence.

``observed_execution`` runs the genuine P8R chain (P8O→P8P→P8Q→P8R) so the
persisted evidence is fingerprint-consistent with what the runner produces. The
synthetic ``*_evidence`` builders drive the review-policy state machine without a
database; each is internally consistent because its aggregate metrics and
rollback summary are derived by the runner's own ``_aggregate`` / ``_rule_summary``.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
    CandidateScoringCanaryDailyObservation,
    CandidateScoringCanaryExecutionEvidence,
    RollbackRuleEvaluationResult,
    candidate_canary_execution_fingerprint,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
)
from backend.portfolio.factor_candidate_canary_execution_runner import (
    _aggregate,
    _rule_summary,
    run_candidate_scoring_canary_execution,
)
from backend.portfolio.factor_candidate_canary_models import (
    CanaryRollbackAction,
    CanaryRollbackOperator,
    CanaryRollbackSeverity,
)
from backend.tests.p8r_execution_fixtures import execution_context


KST = ZoneInfo("Asia/Seoul")
P8S_NOW = datetime(2026, 7, 5, 10, 0, tzinfo=KST)
P8S_GENERATED_AT = datetime(2026, 7, 4, 18, 0, tzinfo=KST)

_OBSERVATION_DATES = [
    date(2026, 6, 29),
    date(2026, 6, 30),
    date(2026, 7, 1),
    date(2026, 7, 2),
    date(2026, 7, 3),
]

_PLACEHOLDER_ID = "CSCE-" + "0" * 24
_PLACEHOLDER_FP = "0" * 64


def _fp(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()


def _adoption_id(seed: str) -> str:
    return "FSA-" + hashlib.sha256(seed.encode()).hexdigest()[:24]


def _plan_id(seed: str) -> str:
    return "CSCP-" + hashlib.sha256(seed.encode()).hexdigest()[:24]


def permissive_execution_review_policy() -> CandidateCanaryExecutionReviewPolicy:
    """Loosen every threshold so real fixture evidence can reach REVIEW_CANDIDATE."""
    return CandidateCanaryExecutionReviewPolicy(
        min_observation_days=1,
        max_allowed_breached_rule_count=0,
        max_allowed_breached_day_ratio=Decimal("1"),
        max_allowed_worst_top_n_drift_ratio=Decimal("1"),
        max_allowed_replay_parity_failures=0,
        require_operator_review=True,
    )


def _rule_result(rule_id: str, metric: str, *, passed: bool) -> RollbackRuleEvaluationResult:
    return RollbackRuleEvaluationResult(
        rule_id=rule_id,
        metric=metric,
        observed_value=Decimal("0.1"),
        operator=CanaryRollbackOperator.GT,
        threshold=Decimal("0.5"),
        passed=passed,
        severity=CanaryRollbackSeverity.WARN,
        action=CanaryRollbackAction.REQUIRE_OPERATOR_REVIEW,
        reason_code=f"P8R_{rule_id}_{'PASSED' if passed else 'BREACHED'}",
    )


def _daily(
    as_of_date: date,
    *,
    breached: bool = False,
    overlap: str = "0.95",
    replay_passed: bool = True,
    adopted: bool = True,
) -> CandidateScoringCanaryDailyObservation:
    results = [
        _rule_result("P8Q-RB-TOP-N-OVERLAP", "top_n_overlap_ratio", passed=not breached)
    ]
    return CandidateScoringCanaryDailyObservation(
        as_of_date=as_of_date,
        candidate_fingerprint=_fp(f"candidate-{as_of_date}"),
        legacy_output_fingerprint=_fp(f"legacy-{as_of_date}"),
        adopted_output_fingerprint=_fp(f"adopted-{as_of_date}") if adopted else None,
        top_n_overlap_ratio=Decimal(overlap),
        top_n_drift_ratio=Decimal("1") - Decimal(overlap),
        mean_rank_delta=Decimal("0.5"),
        max_rank_delta=Decimal("1"),
        sector_shift_count=0,
        daily_churn_ratio=Decimal("0.05"),
        replay_parity_passed=replay_passed,
        rollback_rule_results=results,
        breach_detected=breached,
        breach_reason_codes=[results[0].reason_code] if breached else [],
    )


def _finalize(
    *,
    status: CandidateCanaryExecutionStatus,
    adoption_id: str | None,
    daily: list[CandidateScoringCanaryDailyObservation],
    reason_codes: list[str],
    seed: str,
) -> CandidateScoringCanaryExecutionEvidence:
    metrics = _aggregate(daily)
    summary = _rule_summary(daily)
    draft = CandidateScoringCanaryExecutionEvidence.model_construct(
        execution_id=_PLACEHOLDER_ID,
        status=status,
        source_plan_id=_plan_id(seed),
        source_plan_output_fingerprint=_fp(f"plan-output-{seed}"),
        adoption_id=adoption_id,
        policy_fingerprint=_fp(f"policy-{seed}") if adoption_id else None,
        start_date=daily[0].as_of_date,
        end_date=daily[-1].as_of_date,
        daily_observations=daily,
        aggregate_rollback_rule_summary=summary,
        reason_codes=sorted(set(reason_codes)),
        missing_inputs=[],
        generated_at=P8S_GENERATED_AT,
        output_fingerprint=_PLACEHOLDER_FP,
        **metrics,
    )
    fingerprint = candidate_canary_execution_fingerprint(draft)
    data = draft.model_dump(mode="python")
    data["output_fingerprint"] = fingerprint
    data["execution_id"] = "CSCE-" + fingerprint[:24]
    return CandidateScoringCanaryExecutionEvidence.model_validate(data)


def observed_evidence(seed: str = "observed") -> CandidateScoringCanaryExecutionEvidence:
    daily = [_daily(day) for day in _OBSERVATION_DATES]
    return _finalize(
        status=CandidateCanaryExecutionStatus.CANARY_OBSERVED,
        adoption_id=_adoption_id(seed),
        daily=daily,
        reason_codes=[
            "P8R_READ_ONLY_CANARY_NO_APPLY",
            "P8R_CANARY_OBSERVATION_CRITERIA_MET",
        ],
        seed=seed,
    )


def breached_evidence(seed: str = "breached") -> CandidateScoringCanaryExecutionEvidence:
    daily = [
        _daily(_OBSERVATION_DATES[0]),
        _daily(_OBSERVATION_DATES[1]),
        _daily(_OBSERVATION_DATES[2], breached=True, overlap="0.30"),
        _daily(_OBSERVATION_DATES[3], breached=True, overlap="0.25"),
        _daily(_OBSERVATION_DATES[4]),
    ]
    return _finalize(
        status=CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED,
        adoption_id=_adoption_id(seed),
        daily=daily,
        reason_codes=[
            "P8R_READ_ONLY_CANARY_NO_APPLY",
            "P8R_CANARY_BREACH_DETECTED",
        ],
        seed=seed,
    )


def legacy_only_evidence(seed: str = "legacy") -> CandidateScoringCanaryExecutionEvidence:
    daily = [_daily(day, adopted=False) for day in _OBSERVATION_DATES]
    return _finalize(
        status=CandidateCanaryExecutionStatus.CANARY_OBSERVED,
        adoption_id=None,
        daily=daily,
        reason_codes=["P8R_READ_ONLY_CANARY_NO_APPLY"],
        seed=seed,
    )


def not_ready_evidence(seed: str = "not-ready") -> CandidateScoringCanaryExecutionEvidence:
    daily = [_daily(day) for day in _OBSERVATION_DATES[:2]]
    return _finalize(
        status=CandidateCanaryExecutionStatus.NOT_READY,
        adoption_id=_adoption_id(seed),
        daily=daily,
        reason_codes=[
            "P8R_READ_ONLY_CANARY_NO_APPLY",
            "P8R_INSUFFICIENT_OBSERVATION_DAYS",
        ],
        seed=seed,
    )


async def observed_execution(
    database, *, day_count: int = 6
) -> CandidateScoringCanaryExecutionEvidence:
    """Genuine P8R runner evidence (CANARY_OBSERVED with an adoption)."""
    plan, daily_inputs, config = await execution_context(database, day_count=day_count)
    return run_candidate_scoring_canary_execution(
        plan, daily_inputs, config, now=P8S_GENERATED_AT
    )


async def record_execution(session, evidence):
    repository = CandidateCanaryExecutionRepository(session)
    receipt = await repository.record_evidence(evidence, now=P8S_NOW)
    await session.flush()
    return receipt


__all__ = [
    "P8S_NOW",
    "P8S_GENERATED_AT",
    "permissive_execution_review_policy",
    "observed_evidence",
    "breached_evidence",
    "legacy_only_evidence",
    "not_ready_evidence",
    "observed_execution",
    "record_execution",
]
