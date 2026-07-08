from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_daily_capture_models import (
    CANDIDATE_DAILY_CAPTURE_SCHEMA_VERSION,
    DailyCaptureMonitoringStatus,
    DailyCaptureRunMode,
    TradingDayCaptureStatus,
    compute_monitoring_status,
    daily_capture_monitoring_fingerprint,
    ranking_daily_capture_entry_fingerprint,
)
from backend.tests.p8x_fixtures import run_monitoring


def _entry(as_of, status):
    base = {
        "as_of_date": as_of,
        "status": status.value,
        "capture_id": None,
        "comparison_report_id": None,
        "comparison_status": None,
        "legacy_capture_source": None,
        "reason_code": "R",
        "detail": None,
    }
    from backend.portfolio.factor_candidate_daily_capture_models import (
        TradingDayCaptureEntry,
    )

    return TradingDayCaptureEntry(
        **base, entry_fingerprint=ranking_daily_capture_entry_fingerprint(base)
    )


def test_schema_and_enums():
    assert CANDIDATE_DAILY_CAPTURE_SCHEMA_VERSION == "p8x.v1"
    assert {m.value for m in DailyCaptureRunMode} == {"PLAN", "EXECUTE"}
    assert {s.value for s in TradingDayCaptureStatus} == {
        "PLANNED",
        "CAPTURED",
        "BREACH_FLAGGED",
        "SKIPPED_DUPLICATE",
        "MISSING",
        "SHADOW_INACTIVE",
        "FAILED",
    }


def test_monitoring_status_computation():
    days = [date(2026, 7, 3), date(2026, 7, 6)]
    plan = [_entry(days[0], TradingDayCaptureStatus.PLANNED)]
    assert (
        compute_monitoring_status(DailyCaptureRunMode.PLAN, plan)
        is DailyCaptureMonitoringStatus.MONITORING_PLANNED
    )
    ok = [_entry(days[0], TradingDayCaptureStatus.CAPTURED)]
    assert (
        compute_monitoring_status(DailyCaptureRunMode.EXECUTE, ok)
        is DailyCaptureMonitoringStatus.MONITORING_OK
    )
    breach = [
        _entry(days[0], TradingDayCaptureStatus.CAPTURED),
        _entry(days[1], TradingDayCaptureStatus.BREACH_FLAGGED),
    ]
    assert (
        compute_monitoring_status(DailyCaptureRunMode.EXECUTE, breach)
        is DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED
    )
    attention = [
        _entry(days[0], TradingDayCaptureStatus.BREACH_FLAGGED),
        _entry(days[1], TradingDayCaptureStatus.FAILED),
    ]
    assert (
        compute_monitoring_status(DailyCaptureRunMode.EXECUTE, attention)
        is DailyCaptureMonitoringStatus.MONITORING_ATTENTION
    )


def test_summary_id_binds_to_fingerprint(tmp_path):
    summary = run_monitoring(tmp_path)
    assert summary.summary_id == "CDMS-" + summary.output_fingerprint[:24]
    assert (
        daily_capture_monitoring_fingerprint(summary) == summary.output_fingerprint
    )


def test_summary_flags_pinned(tmp_path):
    summary = run_monitoring(tmp_path)
    for field in (
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "ranking_replacement_allowed",
        "ranking_application_allowed",
        "kis_path_allowed",
        "rollback_execution_allowed",
        "submitted",
    ):
        assert getattr(summary, field) is False, field
    assert summary.network_calls == 0


def test_summary_rejects_count_mismatch(tmp_path):
    summary = run_monitoring(tmp_path)
    payload = summary.model_dump(mode="python")
    payload["captured_count"] = 99
    with pytest.raises(ValidationError, match="captured_count"):
        type(summary).model_validate(payload)


def test_summary_rejects_status_mismatch(tmp_path):
    summary = run_monitoring(tmp_path)
    payload = summary.model_dump(mode="python")
    payload["monitoring_status"] = "MONITORING_ATTENTION"
    with pytest.raises(ValidationError, match="monitoring_status"):
        type(summary).model_validate(payload)


def test_summary_rejects_tampered_entry(tmp_path):
    summary = run_monitoring(tmp_path)
    payload = summary.model_dump(mode="python")
    payload["entries"][0]["reason_code"] = "TAMPERED"
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        type(summary).model_validate(payload)


def test_summary_rejects_duplicate_days(tmp_path):
    summary = run_monitoring(tmp_path)
    payload = summary.model_dump(mode="python")
    payload["entries"][1]["as_of_date"] = payload["entries"][0]["as_of_date"]
    with pytest.raises(ValidationError):
        type(summary).model_validate(payload)


def test_summary_requires_aware_generated_at(tmp_path):
    summary = run_monitoring(tmp_path)
    payload = summary.model_dump(mode="python")
    payload["generated_at"] = datetime(2026, 7, 8, 9, 0)
    with pytest.raises(ValidationError, match="timezone-aware"):
        type(summary).model_validate(payload)
