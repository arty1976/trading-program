"""P8P deterministic aggregation over replay-verified P8O evidence."""

from __future__ import annotations

from datetime import timedelta, datetime
from decimal import Decimal, ROUND_CEILING

from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowDailyRollup,
    CandidateShadowMultidayAggregationConfig,
    CandidateShadowMultidayEvidence,
    CandidateShadowMultidayStatus,
    CandidateShadowSectorRollup,
    candidate_shadow_multiday_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateMovement,
    CandidateShadowRolloutStatus,
    StoredCandidateShadowValidation,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
    CandidateShadowRepositoryError,
)


class CandidateShadowMultidayAggregationError(RuntimeError):
    """Raised when a P8P aggregation cannot be performed safely."""


async def aggregate_candidate_shadow_multiday(
    repository: CandidateShadowRepository,
    config: CandidateShadowMultidayAggregationConfig,
    *,
    now: datetime,
) -> CandidateShadowMultidayEvidence:
    try:
        stored = await repository.list_validations(
            start_date=config.start_date,
            end_date=config.end_date,
        )
    except CandidateShadowRepositoryError:
        return build_candidate_shadow_multiday_evidence(
            [], config, now=now, source_failure="P8P_P8O_REPLAY_PARITY_FAILED"
        )
    return build_candidate_shadow_multiday_evidence(stored, config, now=now)


def build_candidate_shadow_multiday_evidence(
    stored: list[StoredCandidateShadowValidation],
    config: CandidateShadowMultidayAggregationConfig,
    *,
    now: datetime,
    source_failure: str | None = None,
) -> CandidateShadowMultidayEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateShadowMultidayAggregationError("P8P_TIME_NOT_AWARE")
    ordered = sorted(
        stored,
        key=lambda item: (item.evidence.as_of_date, item.evidence.validation_id),
    )
    if any(
        item.evidence.as_of_date < config.start_date
        or item.evidence.as_of_date > config.end_date
        for item in ordered
    ):
        raise CandidateShadowMultidayAggregationError("P8P_EVIDENCE_OUTSIDE_WINDOW")

    base_rollups = [_daily_rollup(item) for item in ordered]
    overlap_mean = _mean([item.top_n_overlap_ratio for item in base_rollups])
    sector_mean = _mean(
        [Decimal(item.sector_shift_count) for item in base_rollups if item.sector_shift_count is not None]
    )
    daily_rollups = [
        _with_outlier(item, overlap_mean=overlap_mean, sector_mean=sector_mean, config=config)
        for item in base_rollups
    ]
    count = len(daily_rollups)
    candidate_count = sum(
        item.rollout_status is CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE
        for item in daily_rollups
    )
    policies = sorted({item.policy_fingerprint for item in daily_rollups if item.policy_fingerprint})
    adoptions = sorted({item.adoption_id for item in daily_rollups if item.adoption_id})
    missing: list[str] = []
    if daily_rollups and any(item.policy_fingerprint is None for item in daily_rollups):
        missing.append("policy_fingerprint")
    if daily_rollups and any(item.adoption_id is None for item in daily_rollups):
        missing.append("adoption_id")
    if daily_rollups and any(item.sector_shift_count is None for item in daily_rollups):
        missing.append("sector_breakdown")
    if config.regime_breakdown_required:
        missing.append("regime_breakdown")

    metrics = {
        "rollout_candidate_ratio": _ratio(candidate_count, count),
        "mean_top_n_overlap_ratio": _mean([item.top_n_overlap_ratio for item in daily_rollups]),
        "worst_top_n_overlap_ratio": min((item.top_n_overlap_ratio for item in daily_rollups), default=Decimal("0")),
        "mean_rank_delta": _mean([item.mean_abs_rank_delta for item in daily_rollups]),
        "worst_rank_delta": max((item.max_abs_rank_delta for item in daily_rollups), default=Decimal("0")),
        "mean_score_delta": _mean([item.mean_abs_score_delta for item in daily_rollups]),
        "worst_score_delta": max((item.max_abs_score_delta for item in daily_rollups), default=Decimal("0")),
        "mean_top_n_drift_ratio": _mean([item.top_n_drift_ratio for item in daily_rollups]),
        "worst_top_n_drift_ratio": max((item.top_n_drift_ratio for item in daily_rollups), default=Decimal("0")),
        "sector_shift_days_ratio": _ratio(
            sum((item.sector_shift_count or 0) > 0 for item in daily_rollups), count
        ),
        "churn_ratio": _mean([item.churn_ratio for item in daily_rollups]),
        "outlier_day_ratio": _ratio(sum(item.is_outlier_day for item in daily_rollups), count),
    }
    status, reasons = _status(
        config,
        daily_rollups,
        policies=policies,
        adoptions=adoptions,
        missing=missing,
        metrics=metrics,
        source_failure=source_failure,
    )
    payload = {
        "status": status.value,
        "start_date": config.start_date,
        "end_date": config.end_date,
        "validation_day_count": count,
        "rollout_candidate_day_count": candidate_count,
        "unique_policy_fingerprints": policies,
        "unique_adoption_ids": adoptions,
        "daily_rollups": daily_rollups,
        "regime_rollups": [],
        "sector_rollups": _sector_rollups(ordered),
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
        "candidate_ranking_apply_allowed": False,
        "target_weight_generation_allowed": False,
        "order_intent_generation_allowed": False,
        "paper_order_generation_allowed": False,
        "oms_draft_generation_allowed": False,
        **metrics,
    }
    fingerprint = candidate_shadow_multiday_fingerprint(payload)
    if config.output_fingerprint is not None and config.output_fingerprint != fingerprint:
        raise CandidateShadowMultidayAggregationError("P8P_OUTPUT_FINGERPRINT_MISMATCH")
    aggregation_id = "CSMR-" + fingerprint[:24]
    if config.aggregation_id is not None and config.aggregation_id != aggregation_id:
        raise CandidateShadowMultidayAggregationError("P8P_AGGREGATION_ID_MISMATCH")
    return CandidateShadowMultidayEvidence(
        aggregation_id=aggregation_id,
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _daily_rollup(stored: StoredCandidateShadowValidation) -> CandidateShadowDailyRollup:
    evidence = stored.evidence
    rank_deltas = [abs(Decimal(row.rank_delta)) for row in stored.rows if row.rank_delta is not None]
    score_deltas = [abs(row.score_delta) for row in stored.rows if row.score_delta is not None]
    overlap = (
        Decimal(evidence.top_n_overlap) / Decimal(evidence.top_n)
        if evidence.top_n_overlap is not None
        else Decimal("0")
    )
    movements = {movement: 0 for movement in CandidateMovement}
    for row in stored.rows:
        movements[row.movement] += 1
    churn_count = sum(
        movements[item]
        for item in (
            CandidateMovement.PROMOTED,
            CandidateMovement.DEMOTED,
            CandidateMovement.NEW_TOP_N,
            CandidateMovement.DROPPED_FROM_TOP_N,
        )
    )
    return CandidateShadowDailyRollup(
        as_of_date=evidence.as_of_date,
        shadow_validation_id=evidence.validation_id,
        source_status=evidence.status,
        rollout_status=stored.rollout_status,
        adoption_id=evidence.adoption_id,
        policy_fingerprint=evidence.policy_fingerprint,
        candidate_count=evidence.candidate_count,
        changed_symbol_count=evidence.changed_symbol_count or 0,
        top_n=evidence.top_n,
        top_n_overlap_ratio=overlap,
        top_n_drift_ratio=Decimal("1") - overlap if evidence.top_n_overlap is not None else Decimal("0"),
        mean_abs_rank_delta=_mean(rank_deltas),
        max_abs_rank_delta=max(rank_deltas, default=Decimal("0")),
        mean_abs_score_delta=_mean(score_deltas),
        max_abs_score_delta=max(score_deltas, default=Decimal("0")),
        sector_shift_count=(
            sum(item.count_delta != 0 for item in stored.sector_shifts)
            if evidence.sector_distribution_shift is not None
            else None
        ),
        promoted_count=movements[CandidateMovement.PROMOTED],
        demoted_count=movements[CandidateMovement.DEMOTED],
        new_top_n_count=movements[CandidateMovement.NEW_TOP_N],
        dropped_from_top_n_count=movements[CandidateMovement.DROPPED_FROM_TOP_N],
        churn_ratio=_ratio(churn_count, evidence.candidate_count),
        reason_codes=stored.rollout_reason_codes,
    )


def _with_outlier(
    item: CandidateShadowDailyRollup,
    *,
    overlap_mean: Decimal,
    sector_mean: Decimal,
    config: CandidateShadowMultidayAggregationConfig,
) -> CandidateShadowDailyRollup:
    sector_ceiling = max(
        1,
        int((sector_mean * Decimal("2")).to_integral_value(rounding=ROUND_CEILING)),
    )
    outlier = (
        item.top_n_overlap_ratio < overlap_mean * Decimal("0.75")
        or item.max_abs_rank_delta > config.max_worst_rank_delta
        or item.top_n_drift_ratio > config.max_worst_top_n_drift_ratio
        or (item.sector_shift_count is not None and item.sector_shift_count > sector_ceiling)
    )
    reasons = list(item.reason_codes)
    if outlier:
        reasons.append("P8P_OUTLIER_DAY")
    return item.model_copy(
        update={"is_outlier_day": outlier, "reason_codes": sorted(set(reasons))}
    )


def _sector_rollups(
    stored: list[StoredCandidateShadowValidation],
) -> list[CandidateShadowSectorRollup]:
    grouped: dict[str, list[tuple[int, int, int]]] = {}
    for item in stored:
        for shift in item.sector_shifts:
            grouped.setdefault(shift.sector, []).append(
                (shift.legacy_top_n_count, shift.adopted_top_n_count, shift.count_delta)
            )
    result: list[CandidateShadowSectorRollup] = []
    for sector, values in sorted(grouped.items()):
        result.append(
            CandidateShadowSectorRollup(
                sector=sector,
                day_count=len(values),
                mean_legacy_top_n_count=_mean([Decimal(value[0]) for value in values]),
                mean_adopted_top_n_count=_mean([Decimal(value[1]) for value in values]),
                mean_count_delta=_mean([Decimal(value[2]) for value in values]),
                max_abs_count_delta=max(abs(value[2]) for value in values),
                shifted_day_ratio=_ratio(sum(value[2] != 0 for value in values), len(values)),
            )
        )
    return result


def _status(
    config: CandidateShadowMultidayAggregationConfig,
    daily: list[CandidateShadowDailyRollup],
    *,
    policies: list[str],
    adoptions: list[str],
    missing: list[str],
    metrics: dict[str, Decimal],
    source_failure: str | None,
) -> tuple[CandidateShadowMultidayStatus, list[str]]:
    if source_failure:
        return CandidateShadowMultidayStatus.FAIL, [source_failure]
    if not daily:
        return CandidateShadowMultidayStatus.NOT_READY, ["P8P_NO_SHADOW_VALIDATIONS"]
    if len({item.as_of_date for item in daily}) != len(daily):
        return CandidateShadowMultidayStatus.FAIL, ["P8P_MULTIPLE_VALIDATIONS_PER_DAY"]
    reasons: list[str] = []
    if len(daily) < config.min_validation_days:
        reasons.append("P8P_INSUFFICIENT_VALIDATION_DAYS")
    if config.require_consecutive_days:
        ordered_dates = sorted(item.as_of_date for item in daily)
        if any(right - left != timedelta(days=1) for left, right in zip(ordered_dates, ordered_dates[1:])):
            reasons.append("P8P_NON_CONSECUTIVE_VALIDATION_DAYS")
    if config.expected_policy_fingerprint is not None and any(
        item.policy_fingerprint != config.expected_policy_fingerprint for item in daily
    ):
        reasons.append("P8P_POLICY_FINGERPRINT_MISMATCH")
    if config.expected_adoption_id is not None and any(
        item.adoption_id != config.expected_adoption_id for item in daily
    ):
        reasons.append("P8P_ADOPTION_ID_MISMATCH")
    if len(policies) > 1 and config.expected_policy_fingerprint is None:
        reasons.append("P8P_MULTIPLE_POLICIES_IN_WINDOW")
    if len(adoptions) > 1 and config.expected_adoption_id is None:
        reasons.append("P8P_MULTIPLE_ADOPTIONS_IN_WINDOW")
    if config.regime_breakdown_required and "regime_breakdown" in missing:
        reasons.append("P8P_REGIME_BREAKDOWN_REQUIRED")
    if config.sector_breakdown_required and "sector_breakdown" in missing:
        reasons.append("P8P_SECTOR_BREAKDOWN_REQUIRED")
    if reasons:
        return CandidateShadowMultidayStatus.FAIL, sorted(reasons)
    if all(item.rollout_status is CandidateShadowRolloutStatus.REVIEW_ONLY for item in daily):
        return CandidateShadowMultidayStatus.REVIEW_ONLY, ["P8P_REVIEW_ONLY_WINDOW"]

    checks = (
        (metrics["rollout_candidate_ratio"] < config.min_rollout_candidate_ratio, "P8P_ROLLOUT_CANDIDATE_RATIO_BELOW_MINIMUM"),
        (metrics["mean_top_n_overlap_ratio"] < config.min_mean_top_n_overlap_ratio, "P8P_MEAN_TOP_N_OVERLAP_BELOW_MINIMUM"),
        (metrics["worst_top_n_overlap_ratio"] < config.min_worst_top_n_overlap_ratio, "P8P_WORST_TOP_N_OVERLAP_BELOW_MINIMUM"),
        (metrics["mean_rank_delta"] > config.max_mean_rank_delta, "P8P_MEAN_RANK_DELTA_ABOVE_MAXIMUM"),
        (metrics["worst_rank_delta"] > config.max_worst_rank_delta, "P8P_WORST_RANK_DELTA_ABOVE_MAXIMUM"),
        (metrics["mean_top_n_drift_ratio"] > config.max_mean_top_n_drift_ratio, "P8P_MEAN_TOP_N_DRIFT_ABOVE_MAXIMUM"),
        (metrics["worst_top_n_drift_ratio"] > config.max_worst_top_n_drift_ratio, "P8P_WORST_TOP_N_DRIFT_ABOVE_MAXIMUM"),
        (metrics["sector_shift_days_ratio"] > config.max_sector_shift_days_ratio, "P8P_SECTOR_SHIFT_DAYS_ABOVE_MAXIMUM"),
        (metrics["churn_ratio"] > config.max_churn_ratio, "P8P_CHURN_RATIO_ABOVE_MAXIMUM"),
        (metrics["outlier_day_ratio"] > config.max_outlier_day_ratio, "P8P_OUTLIER_DAY_RATIO_ABOVE_MAXIMUM"),
    )
    blocked = [reason for failed, reason in checks if failed]
    if blocked:
        return CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED, sorted(blocked)
    return CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE, [
        "P8P_STAGED_ROLLOUT_CRITERIA_MET",
        "P8P_REVIEW_ONLY_NO_SUBMIT",
    ]


def _mean(values: list[Decimal]) -> Decimal:
    return sum(values, Decimal("0")) / Decimal(len(values)) if values else Decimal("0")


def _ratio(numerator: int, denominator: int) -> Decimal:
    return Decimal(numerator) / Decimal(denominator) if denominator else Decimal("0")
