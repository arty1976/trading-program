"""P8X daily capture orchestrator: plan and run P8W captures across trading days.

For a window of expected trading days the orchestrator decides, per day:

* already captured (present in the P8W capture manifest) -> SKIPPED_DUPLICATE,
* the P8U journal is not SHADOW_ACTIVE -> SHADOW_INACTIVE,
* no P5C engine-output / row request supplied -> MISSING,
* PLAN mode -> PLANNED (dry classification, no capture),
* EXECUTE mode -> run the P8W capture (which writes the P8V dual-write records
  and the daily comparison report), yielding CAPTURED, BREACH_FLAGGED, or
  FAILED.

It then aggregates an operator monitoring summary. The orchestrator never gains
authority beyond P8W/P8V: the P5C candidate selection is never replaced and no
target / order / OMS / KIS path is reachable.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.backtest.factor_scoring import FactorScoringPolicy
from backend.portfolio.factor_candidate_daily_capture_manifest import (
    read_captured_trading_days,
    write_daily_capture_monitoring_summary,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
    DailyCaptureRunMode,
    TradingDayCaptureEntry,
    TradingDayCaptureStatus,
    compute_monitoring_status,
    daily_capture_monitoring_fingerprint,
    ranking_daily_capture_entry_fingerprint,
)
from backend.portfolio.factor_candidate_dualwrite_capture_manifest import (
    write_dualwrite_capture_manifest,
)
from backend.portfolio.factor_candidate_dualwrite_capture_runner import (
    capture_p5c_dualwrite,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowComparisonPolicy,
    ShadowDailyComparisonStatus,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


class CandidateDailyCaptureError(RuntimeError):
    """Raised when the P8X orchestration must fail closed."""


class DailyCaptureRequest(BaseModel):
    """One trading day's P5C engine output / raw factor rows for capture."""

    model_config = ConfigDict(extra="forbid", frozen=True, arbitrary_types_allowed=True)

    as_of_date: date
    rows: list[FactorInputRow] = Field(min_length=2)
    legacy_scores: dict[str, str] | None = None


def run_daily_capture_monitoring(
    *,
    run_mode: DailyCaptureRunMode,
    expected_trading_days: list[date],
    requests: dict[date, DailyCaptureRequest],
    policy: FactorScoringPolicy,
    journal_state: RankingActivationJournalState,
    store_path,
    now: datetime,
    capture_manifest_path=None,
    report_path=None,
    summary_manifest_path=None,
    comparison_policy: ShadowComparisonPolicy | None = None,
    expected_policy_fingerprint: str | None = None,
    candidate_selection_replacement_requested: bool = False,
    adopted_ranking_authoritative_requested: bool = False,
    rollback_execution_requested: bool = False,
    target_order_path_requested: bool = False,
) -> DailyCaptureMonitoringSummary:
    if now.tzinfo is None or now.utcoffset() is None:
        raise CandidateDailyCaptureError("P8X_TIME_NOT_AWARE")
    if candidate_selection_replacement_requested or adopted_ranking_authoritative_requested:
        raise CandidateDailyCaptureError("P8X_SELECTION_REPLACEMENT_FORBIDDEN")
    if rollback_execution_requested:
        raise CandidateDailyCaptureError("P8X_ROLLBACK_EXECUTION_FORBIDDEN")
    if target_order_path_requested:
        raise CandidateDailyCaptureError("P8X_TARGET_ORDER_PATH_FORBIDDEN")
    if not expected_trading_days:
        raise CandidateDailyCaptureError("P8X_NO_EXPECTED_TRADING_DAYS")
    ordered_days = sorted(set(expected_trading_days))
    if len(ordered_days) != len(expected_trading_days):
        raise CandidateDailyCaptureError("P8X_DUPLICATE_TRADING_DAY")

    shadow_active = (
        journal_state.current_state is RankingRolloutActivationState.SHADOW_ACTIVE
        and journal_state.output_mode is RankingRolloutOutputMode.DUAL_WRITE_SHADOW
        and journal_state.last_transition_id is not None
    )
    captured_days = (
        read_captured_trading_days(capture_manifest_path)
        if capture_manifest_path is not None
        else set()
    )

    entries: list[TradingDayCaptureEntry] = []
    missing_inputs: list[str] = []
    for as_of in ordered_days:
        if as_of in captured_days:
            entries.append(
                _entry(
                    as_of,
                    TradingDayCaptureStatus.SKIPPED_DUPLICATE,
                    "P8X_ALREADY_CAPTURED",
                )
            )
            continue
        if not shadow_active:
            entries.append(
                _entry(
                    as_of,
                    TradingDayCaptureStatus.SHADOW_INACTIVE,
                    "P8X_SHADOW_NOT_ACTIVE",
                )
            )
            continue
        request = requests.get(as_of)
        if request is None:
            missing_inputs.append(f"engine_output:{as_of.isoformat()}")
            entries.append(
                _entry(
                    as_of,
                    TradingDayCaptureStatus.MISSING,
                    "P8X_ENGINE_OUTPUT_MISSING",
                )
            )
            continue
        if run_mode is DailyCaptureRunMode.PLAN:
            entries.append(
                _entry(as_of, TradingDayCaptureStatus.PLANNED, "P8X_CAPTURE_PLANNED")
            )
            continue
        entries.append(
            _execute_day(
                as_of,
                request=request,
                policy=policy,
                journal_state=journal_state,
                store_path=store_path,
                now=now,
                capture_manifest_path=capture_manifest_path,
                report_path=report_path,
                comparison_policy=comparison_policy,
                expected_policy_fingerprint=expected_policy_fingerprint,
            )
        )

    summary = _build_summary(
        run_mode=run_mode,
        journal_state=journal_state,
        shadow_active=shadow_active,
        plan_start=ordered_days[0],
        plan_end=ordered_days[-1],
        entries=entries,
        missing_inputs=missing_inputs,
        now=now,
    )
    if summary_manifest_path is not None:
        write_daily_capture_monitoring_summary(summary_manifest_path, summary)
    return summary


def _execute_day(
    as_of: date,
    *,
    request: DailyCaptureRequest,
    policy: FactorScoringPolicy,
    journal_state: RankingActivationJournalState,
    store_path,
    now: datetime,
    capture_manifest_path,
    report_path,
    comparison_policy: ShadowComparisonPolicy | None,
    expected_policy_fingerprint: str | None,
) -> TradingDayCaptureEntry:
    from decimal import Decimal

    legacy_scores = (
        {symbol: Decimal(str(score)) for symbol, score in request.legacy_scores.items()}
        if request.legacy_scores is not None
        else None
    )
    try:
        evidence, report = capture_p5c_dualwrite(
            as_of_date=as_of,
            rows=request.rows,
            policy=policy,
            journal_state=journal_state,
            store_path=store_path,
            now=now,
            legacy_scores=legacy_scores,
            expected_policy_fingerprint=expected_policy_fingerprint,
            report_path=report_path,
            comparison_policy=comparison_policy,
            run_compare=True,
        )
        if capture_manifest_path is not None:
            write_dualwrite_capture_manifest(capture_manifest_path, evidence)
    except Exception as exc:  # fail-closed: one bad day never aborts the window
        return _entry(
            as_of,
            TradingDayCaptureStatus.FAILED,
            _failure_reason(exc),
            detail=str(exc)[:300],
        )
    breached = (
        report is not None
        and report.status is ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE
    )
    status = (
        TradingDayCaptureStatus.BREACH_FLAGGED
        if breached
        else TradingDayCaptureStatus.CAPTURED
    )
    reason = (
        "P8X_SHADOW_BREACH_CANDIDATE" if breached else "P8X_CAPTURE_RECORDED"
    )
    return _entry(
        as_of,
        status,
        reason,
        capture_id=evidence.capture_id,
        comparison_report_id=evidence.comparison_report_id,
        comparison_status=(report.status.value if report is not None else None),
        legacy_capture_source=evidence.legacy_capture_source.value,
    )


def _failure_reason(exc: Exception) -> str:
    message = str(exc).strip().upper()
    token = message.split(":", 1)[0].split()[0] if message else "P8X_CAPTURE_FAILED"
    if token.startswith("P8"):
        return token
    return "P8X_CAPTURE_FAILED"


def _entry(
    as_of: date,
    status: TradingDayCaptureStatus,
    reason_code: str,
    *,
    capture_id: str | None = None,
    comparison_report_id: str | None = None,
    comparison_status: str | None = None,
    legacy_capture_source: str | None = None,
    detail: str | None = None,
) -> TradingDayCaptureEntry:
    base = {
        "as_of_date": as_of,
        "status": status.value,
        "capture_id": capture_id,
        "comparison_report_id": comparison_report_id,
        "comparison_status": comparison_status,
        "legacy_capture_source": legacy_capture_source,
        "reason_code": reason_code.strip().upper(),
        "detail": detail,
    }
    return TradingDayCaptureEntry(
        **base, entry_fingerprint=ranking_daily_capture_entry_fingerprint(base)
    )


def _build_summary(
    *,
    run_mode: DailyCaptureRunMode,
    journal_state: RankingActivationJournalState,
    shadow_active: bool,
    plan_start: date,
    plan_end: date,
    entries: list[TradingDayCaptureEntry],
    missing_inputs: list[str],
    now: datetime,
) -> DailyCaptureMonitoringSummary:
    counts = {status: 0 for status in TradingDayCaptureStatus}
    for entry in entries:
        counts[entry.status] += 1
    monitoring_status = compute_monitoring_status(run_mode, entries)
    reason_codes = [
        "P8X_DAILY_CAPTURE_MONITORED",
        "P8X_RANKING_REPLACEMENT_BLOCKED",
        f"P8X_{monitoring_status.value}",
    ]
    if counts[TradingDayCaptureStatus.BREACH_FLAGGED]:
        reason_codes.append("P8X_BREACH_CANDIDATE_PRESENT")
    if counts[TradingDayCaptureStatus.FAILED]:
        reason_codes.append("P8X_CAPTURE_FAILURE_PRESENT")
    if counts[TradingDayCaptureStatus.MISSING]:
        reason_codes.append("P8X_ENGINE_OUTPUT_MISSING")
    if counts[TradingDayCaptureStatus.SHADOW_INACTIVE]:
        reason_codes.append("P8X_SHADOW_INACTIVE_PRESENT")

    payload = {
        "run_mode": run_mode.value,
        "monitoring_status": monitoring_status.value,
        "activation_transition_id": journal_state.last_transition_id,
        "source_gate_id": journal_state.source_gate_id,
        "adoption_id": journal_state.adoption_id,
        "shadow_active": shadow_active,
        "plan_start_date": plan_start,
        "plan_end_date": plan_end,
        "expected_day_count": len(entries),
        "planned_count": counts[TradingDayCaptureStatus.PLANNED],
        "captured_count": counts[TradingDayCaptureStatus.CAPTURED],
        "breach_count": counts[TradingDayCaptureStatus.BREACH_FLAGGED],
        "skipped_duplicate_count": counts[TradingDayCaptureStatus.SKIPPED_DUPLICATE],
        "missing_count": counts[TradingDayCaptureStatus.MISSING],
        "shadow_inactive_count": counts[TradingDayCaptureStatus.SHADOW_INACTIVE],
        "failed_count": counts[TradingDayCaptureStatus.FAILED],
        "entries": sorted(entries, key=lambda item: item.as_of_date),
        "reason_codes": sorted(set(reason_codes)),
        "missing_inputs": sorted(set(missing_inputs)),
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
        "kis_path_allowed": False,
        "ranking_application_allowed": False,
        "ranking_replacement_allowed": False,
        "candidate_selection_replacement_allowed": False,
        "adopted_ranking_authoritative": False,
        "target_weight_replacement_allowed": False,
        "order_intent_allowed": False,
        "paper_order_allowed": False,
        "oms_draft_allowed": False,
        "rollback_execution_allowed": False,
    }
    fingerprint = daily_capture_monitoring_fingerprint(payload)
    return DailyCaptureMonitoringSummary(
        summary_id="CDMS-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )
