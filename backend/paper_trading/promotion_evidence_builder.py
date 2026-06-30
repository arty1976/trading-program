"""P6G builder that turns a PASS P6F batch into a promotion evidence pack."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable

from backend.paper_trading.replay_batch_contracts import assert_replay_batch_safe
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatch,
    PaperReplayDayResult,
    PromotionStatus,
    ReplayDayStatus,
)
from backend.paper_trading.promotion_evidence_models import (
    DayEvidenceRef,
    EvidenceCriterion,
    EvidenceMetricsSummary,
    EvidenceWarning,
    PromotionEvidencePack,
    promotion_evidence_pack_fingerprint,
)


class PromotionEvidenceError(RuntimeError):
    """Raised when a promotion evidence pack cannot be built safely."""


def build_promotion_evidence_pack(
    batch: PaperReplayBatch,
    *,
    now: datetime,
    warnings: Iterable[EvidenceWarning] | None = None,
) -> PromotionEvidencePack:
    """Validate a PASS batch and emit a fail-closed promotion evidence pack."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise PromotionEvidenceError("PROMOTION_EVIDENCE_TIME_NOT_TIMEZONE_AWARE")

    try:
        assert_replay_batch_safe(batch)
    except Exception as exc:
        raise PromotionEvidenceError("PROMOTION_EVIDENCE_BATCH_UNSAFE") from exc

    if batch.status is not PromotionStatus.PASS:
        raise PromotionEvidenceError("PROMOTION_EVIDENCE_BATCH_NOT_PASS")
    if batch.promotion.status is not PromotionStatus.PASS:
        raise PromotionEvidenceError("PROMOTION_EVIDENCE_DECISION_NOT_PASS")

    criteria = _build_criteria(batch)
    day_evidence = [_day_ref(day) for day in batch.days]
    metrics = batch.metrics
    metrics_summary = EvidenceMetricsSummary(
        scheduled_day_count=metrics.scheduled_day_count,
        trade_session_count=metrics.trade_session_count,
        no_trade_day_count=metrics.no_trade_day_count,
        failure_day_count=metrics.failure_day_count,
        skipped_day_count=metrics.skipped_day_count,
        compounded_return_rate=metrics.compounded_return_rate,
        max_drawdown_rate=metrics.max_drawdown_rate,
        aggregate_turnover_rate=metrics.aggregate_turnover_rate,
        cost_rate=metrics.cost_rate,
        slippage_rate=metrics.slippage_rate,
        risk_guard_block_count=metrics.risk_guard_block_count,
        no_trade_ratio=metrics.no_trade_ratio,
        metrics_fingerprint=metrics.output_fingerprint,
    )

    normalized_warnings = _normalize_warnings(warnings)
    payload = {
        "strategy_id": batch.strategy_id,
        "batch_id": batch.batch_id,
        "batch_fingerprint": batch.output_fingerprint,
        "promotion_decision_id": batch.promotion.decision_id,
        "promotion_status": batch.promotion.status,
        "policy_fingerprint": batch.promotion.policy_fingerprint,
        "start_date": batch.start_date,
        "end_date": batch.end_date,
        "created_at": now,
        "metrics_summary": metrics_summary.model_dump(mode="json"),
        "day_evidence": [item.model_dump(mode="json") for item in day_evidence],
        "criteria": [item.model_dump(mode="json") for item in criteria],
        "warnings": [item.model_dump(mode="json") for item in normalized_warnings],
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = promotion_evidence_pack_fingerprint(payload)
    return PromotionEvidencePack(
        pack_id="PEP-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        metrics_summary=metrics_summary,
        day_evidence=day_evidence,
        criteria=criteria,
        warnings=normalized_warnings,
        **{
            key: value
            for key, value in payload.items()
            if key
            not in {"metrics_summary", "day_evidence", "criteria", "warnings"}
        },
    )


def _build_criteria(batch: PaperReplayBatch) -> list[EvidenceCriterion]:
    metrics = batch.metrics
    promotion = batch.promotion
    pass_days = [day for day in batch.days if day.status is ReplayDayStatus.PASS]

    checks: list[tuple[str, bool, str]] = [
        (
            "PROMOTION_GATE_PASS",
            promotion.status is PromotionStatus.PASS
            and "PROMOTION_GATE_PASS" in promotion.reason_codes,
            "P6F promotion gate returned PASS",
        ),
        (
            "NO_FAILURE_DAYS",
            metrics.failure_day_count == 0,
            "No failure day in the replay batch",
        ),
        (
            "NO_SKIPPED_DAYS",
            metrics.skipped_day_count == 0,
            "No downstream-skipped day in the replay batch",
        ),
        (
            "SUFFICIENT_TRADE_SESSIONS",
            metrics.trade_session_count >= 1,
            f"{metrics.trade_session_count} PASS trade session(s) present",
        ),
        (
            "RECONCILIATION_PASS",
            all(day.reconciliation_pass for day in pass_days),
            "All trade sessions reconciled (P6B PASS)",
        ),
        (
            "REPLAY_FINGERPRINT_MATCH",
            all(day.replay_fingerprints_match for day in pass_days),
            "All trade sessions replay-matched (P6C PASS)",
        ),
        (
            "NETWORK_ISOLATION",
            batch.network_calls == 0
            and all(day.network_calls == 0 for day in batch.days),
            "Zero external network calls across the batch",
        ),
        (
            "OMS_NOT_SUBMITTED",
            not batch.oms_submit_attempted
            and not any(day.oms_submit_attempted for day in batch.days),
            "No OMS submission attempted",
        ),
        (
            "NO_BROKER_IDENTIFIERS",
            not batch.contains_broker_identifiers
            and not any(day.contains_broker_identifiers for day in batch.days),
            "No broker/account identifiers present",
        ),
        (
            "LIVE_FLAGS_DISABLED",
            not promotion.live_auto_enabled and not promotion.kis_real_order_enabled,
            "LIVE_AUTO_ENABLED and KIS_REAL_ORDER_ENABLED remain false",
        ),
    ]

    criteria: list[EvidenceCriterion] = []
    for code, passed, detail in checks:
        if not passed:
            raise PromotionEvidenceError(f"PROMOTION_EVIDENCE_CRITERION_FAILED_{code}")
        criteria.append(EvidenceCriterion(code=code, passed=True, detail=detail))
    return criteria


def _day_ref(day: PaperReplayDayResult) -> DayEvidenceRef:
    if day.status in {ReplayDayStatus.FAIL, ReplayDayStatus.SKIPPED}:
        raise PromotionEvidenceError("PROMOTION_EVIDENCE_DAY_NOT_PROMOTABLE")
    return DayEvidenceRef(
        session_date=day.session_date,
        scenario=day.scenario,
        status=day.status,
        paper_session_id=day.paper_session_id,
        report_id=day.report_id,
        report_fingerprint=day.report_fingerprint,
        session_replay_id=day.session_replay_id,
        session_replay_fingerprint=day.session_replay_fingerprint,
        reconciliation_pass=day.reconciliation_pass,
        replay_fingerprints_match=day.replay_fingerprints_match,
    )


def _normalize_warnings(
    warnings: Iterable[EvidenceWarning] | None,
) -> list[EvidenceWarning]:
    if not warnings:
        return []
    seen: dict[str, EvidenceWarning] = {}
    for warning in warnings:
        if warning.code in seen:
            raise PromotionEvidenceError("PROMOTION_EVIDENCE_DUPLICATE_WARNING")
        seen[warning.code] = warning
    return [seen[code] for code in sorted(seen)]
