"""P8Y fixtures: synthetic P8X monitoring summaries and persistence helpers.

Each ``*_summary`` builder constructs a fingerprint-consistent
``DailyCaptureMonitoringSummary`` for one monitoring outcome (planned / clear /
breach / attention, with or without a shadow-active activation binding) so the
review-policy state machine and the append-only repository can be exercised
without running the full P8X orchestration chain.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
    DailyCaptureRunMode,
    TradingDayCaptureEntry,
    TradingDayCaptureStatus,
    compute_monitoring_status,
    daily_capture_monitoring_fingerprint,
    ranking_daily_capture_entry_fingerprint,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringReview,
    DailyMonitoringReviewDecision,
    daily_monitoring_review_fingerprint,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
)


KST = ZoneInfo("Asia/Seoul")
P8Y_NOW = datetime(2026, 7, 8, 10, 0, tzinfo=KST)
P8Y_GENERATED_AT = datetime(2026, 7, 8, 9, 0, tzinfo=KST)

DAY_1 = date(2026, 7, 3)
DAY_2 = date(2026, 7, 6)
DAY_3 = date(2026, 7, 7)
_WINDOW = (DAY_1, DAY_2, DAY_3)

_PLACEHOLDER_ID = "CDMS-" + "0" * 24
_PLACEHOLDER_FP = "0" * 64


def _crat(seed: str) -> str:
    return "CRAT-" + hashlib.sha256(f"crat-{seed}".encode()).hexdigest()[:24]


def _crrg(seed: str) -> str:
    return "CRRG-" + hashlib.sha256(f"crrg-{seed}".encode()).hexdigest()[:24]


def _fsa(seed: str) -> str:
    return "FSA-" + hashlib.sha256(f"fsa-{seed}".encode()).hexdigest()[:24]


def default_review_policy() -> DailyMonitoringReviewPolicy:
    return DailyMonitoringReviewPolicy()


def _entry(
    as_of: date,
    status: TradingDayCaptureStatus,
    reason_code: str,
    *,
    detail: str | None = None,
) -> TradingDayCaptureEntry:
    payload = {
        "as_of_date": as_of,
        "status": status,
        "capture_id": None,
        "comparison_report_id": None,
        "comparison_status": None,
        "legacy_capture_source": None,
        "reason_code": reason_code.strip().upper(),
        "detail": detail,
    }
    fingerprint = ranking_daily_capture_entry_fingerprint(payload)
    return TradingDayCaptureEntry(**payload, entry_fingerprint=fingerprint)


def _counts(entries: list[TradingDayCaptureEntry]) -> dict[str, int]:
    counts = {status: 0 for status in TradingDayCaptureStatus}
    for entry in entries:
        counts[entry.status] += 1
    return {
        "planned_count": counts[TradingDayCaptureStatus.PLANNED],
        "captured_count": counts[TradingDayCaptureStatus.CAPTURED],
        "breach_count": counts[TradingDayCaptureStatus.BREACH_FLAGGED],
        "skipped_duplicate_count": counts[TradingDayCaptureStatus.SKIPPED_DUPLICATE],
        "missing_count": counts[TradingDayCaptureStatus.MISSING],
        "shadow_inactive_count": counts[TradingDayCaptureStatus.SHADOW_INACTIVE],
        "failed_count": counts[TradingDayCaptureStatus.FAILED],
    }


def build_summary(
    entries: list[TradingDayCaptureEntry],
    *,
    run_mode: DailyCaptureRunMode,
    shadow_active: bool,
    reason_codes: list[str],
    activation_transition_id: str | None = None,
    source_gate_id: str | None = None,
    adoption_id: str | None = None,
    missing_inputs: list[str] | None = None,
    generated_at: datetime = P8Y_GENERATED_AT,
) -> DailyCaptureMonitoringSummary:
    ordered = sorted(entries, key=lambda e: e.as_of_date)
    monitoring_status = compute_monitoring_status(run_mode, ordered)
    draft = DailyCaptureMonitoringSummary.model_construct(
        summary_id=_PLACEHOLDER_ID,
        run_mode=run_mode,
        monitoring_status=monitoring_status,
        activation_transition_id=activation_transition_id,
        source_gate_id=source_gate_id,
        adoption_id=adoption_id,
        shadow_active=shadow_active,
        plan_start_date=ordered[0].as_of_date,
        plan_end_date=ordered[-1].as_of_date,
        expected_day_count=len(ordered),
        entries=ordered,
        reason_codes=sorted({code.strip().upper() for code in reason_codes}),
        missing_inputs=sorted(set(missing_inputs or [])),
        generated_at=generated_at,
        output_fingerprint=_PLACEHOLDER_FP,
        **_counts(ordered),
    )
    fingerprint = daily_capture_monitoring_fingerprint(draft)
    data = draft.model_dump(mode="python")
    data["output_fingerprint"] = fingerprint
    data["summary_id"] = "CDMS-" + fingerprint[:24]
    return DailyCaptureMonitoringSummary.model_validate(data)


def clear_summary(seed: str = "clear") -> DailyCaptureMonitoringSummary:
    entries = [
        _entry(day, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED")
        for day in _WINDOW
    ]
    return build_summary(
        entries,
        run_mode=DailyCaptureRunMode.EXECUTE,
        shadow_active=True,
        reason_codes=["P8X_MONITORING_OK"],
        activation_transition_id=_crat(seed),
        source_gate_id=_crrg(seed),
        adoption_id=_fsa(seed),
    )


def planned_summary(seed: str = "planned") -> DailyCaptureMonitoringSummary:
    entries = [
        _entry(day, TradingDayCaptureStatus.PLANNED, "P8X_PLANNED") for day in _WINDOW
    ]
    return build_summary(
        entries,
        run_mode=DailyCaptureRunMode.PLAN,
        shadow_active=True,
        reason_codes=["P8X_MONITORING_PLANNED"],
        activation_transition_id=_crat(seed),
        source_gate_id=_crrg(seed),
        adoption_id=_fsa(seed),
    )


def breach_summary(seed: str = "breach") -> DailyCaptureMonitoringSummary:
    entries = [
        _entry(DAY_1, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
        _entry(DAY_2, TradingDayCaptureStatus.BREACH_FLAGGED, "P8X_SHADOW_BREACH"),
        _entry(DAY_3, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
    ]
    return build_summary(
        entries,
        run_mode=DailyCaptureRunMode.EXECUTE,
        shadow_active=True,
        reason_codes=["P8X_BREACH_FLAGGED"],
        activation_transition_id=_crat(seed),
        source_gate_id=_crrg(seed),
        adoption_id=_fsa(seed),
    )


def attention_summary(seed: str = "attention") -> DailyCaptureMonitoringSummary:
    entries = [
        _entry(DAY_1, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
        _entry(
            DAY_2,
            TradingDayCaptureStatus.FAILED,
            "P8X_CAPTURE_FAILED",
            detail="capture raised",
        ),
        _entry(DAY_3, TradingDayCaptureStatus.MISSING, "P8X_MISSING_INPUT"),
    ]
    return build_summary(
        entries,
        run_mode=DailyCaptureRunMode.EXECUTE,
        shadow_active=True,
        reason_codes=["P8X_ATTENTION"],
        activation_transition_id=_crat(seed),
        source_gate_id=_crrg(seed),
        adoption_id=_fsa(seed),
        missing_inputs=["engine_output:2026-07-07"],
    )


def unbound_breach_summary(seed: str = "unbound") -> DailyCaptureMonitoringSummary:
    """Breach window that is not shadow-active: an ESCALATE cannot bind rollback."""
    entries = [
        _entry(DAY_1, TradingDayCaptureStatus.CAPTURED, "P8X_CAPTURED"),
        _entry(DAY_2, TradingDayCaptureStatus.BREACH_FLAGGED, "P8X_SHADOW_BREACH"),
        _entry(DAY_3, TradingDayCaptureStatus.SHADOW_INACTIVE, "P8X_SHADOW_INACTIVE"),
    ]
    return build_summary(
        entries,
        run_mode=DailyCaptureRunMode.EXECUTE,
        shadow_active=False,
        reason_codes=["P8X_ATTENTION"],
        activation_transition_id=None,
        source_gate_id=None,
        adoption_id=None,
    )


def make_review(
    summary_id: str,
    decision: str,
    *,
    operator_name: str = "operator",
    reason: str = "reviewed",
    now: datetime = P8Y_NOW,
) -> DailyMonitoringReview:
    payload = {
        "summary_id": summary_id,
        "operator_name": operator_name,
        "decision": DailyMonitoringReviewDecision(decision).value,
        "reason": reason,
        "reviewed_at": now,
    }
    return DailyMonitoringReview(
        review_id="DMRR-" + daily_monitoring_review_fingerprint(payload)[:24],
        **payload,
    )


async def record_summary(session, summary, *, now: datetime = P8Y_NOW):
    repository = CandidateDailyMonitoringRepository(session)
    receipt = await repository.record_summary(summary, now=now)
    await session.flush()
    return receipt


__all__ = [
    "KST",
    "P8Y_NOW",
    "P8Y_GENERATED_AT",
    "DAY_1",
    "DAY_2",
    "DAY_3",
    "default_review_policy",
    "build_summary",
    "clear_summary",
    "planned_summary",
    "breach_summary",
    "attention_summary",
    "unbound_breach_summary",
    "make_review",
    "record_summary",
]
