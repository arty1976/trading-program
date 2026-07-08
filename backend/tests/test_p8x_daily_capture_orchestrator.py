from __future__ import annotations

from datetime import date, datetime

import pytest

from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringStatus,
    DailyCaptureRunMode,
    TradingDayCaptureStatus,
)
from backend.portfolio.factor_candidate_daily_capture_orchestrator import (
    CandidateDailyCaptureError,
    run_daily_capture_monitoring,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    read_shadow_daily_comparisons,
    read_shadow_ranking_outputs,
)
from backend.tests.p8x_fixtures import (
    DAY_1,
    DAY_2,
    DAY_3,
    P8X_NOW,
    capture_policy,
    dry_run_state,
    engine_scores,
    request_for,
    rows_for,
    run_monitoring,
    shadow_active_state,
    two_day_requests,
)


def _statuses(summary):
    return {entry.as_of_date: entry.status for entry in summary.entries}


def test_execute_captures_both_days(tmp_path):
    summary = run_monitoring(tmp_path)
    assert summary.monitoring_status is DailyCaptureMonitoringStatus.MONITORING_OK
    assert summary.captured_count == 2
    stored = read_shadow_ranking_outputs(tmp_path / "store.jsonl")
    assert len(stored) == 4  # legacy + adopted for two days
    reports = read_shadow_daily_comparisons(tmp_path / "reports.jsonl")
    assert len(reports) == 2
    assert "P8X_RANKING_REPLACEMENT_BLOCKED" in summary.reason_codes


def test_plan_mode_does_not_capture(tmp_path):
    summary = run_monitoring(tmp_path, run_mode=DailyCaptureRunMode.PLAN)
    assert summary.monitoring_status is DailyCaptureMonitoringStatus.MONITORING_PLANNED
    assert summary.planned_count == 2
    assert not (tmp_path / "store.jsonl").exists()


def test_missing_engine_output_flagged(tmp_path):
    summary = run_monitoring(
        tmp_path, expected_trading_days=[DAY_1, DAY_2, DAY_3]
    )
    statuses = _statuses(summary)
    assert statuses[DAY_3] is TradingDayCaptureStatus.MISSING
    assert summary.missing_count == 1
    assert summary.monitoring_status is DailyCaptureMonitoringStatus.MONITORING_ATTENTION
    assert f"engine_output:{DAY_3.isoformat()}" in summary.missing_inputs


def test_duplicate_days_skipped_on_rerun(tmp_path):
    run_monitoring(tmp_path)
    rerun = run_monitoring(
        tmp_path,
        store_path=tmp_path / "store2.jsonl",
        report_path=tmp_path / "reports2.jsonl",
        summary_manifest_path=tmp_path / "summaries2.jsonl",
    )
    assert rerun.skipped_duplicate_count == 2
    assert all(
        entry.status is TradingDayCaptureStatus.SKIPPED_DUPLICATE
        for entry in rerun.entries
    )


def test_shadow_inactive_flagged(tmp_path):
    summary = run_monitoring(tmp_path, journal_state=dry_run_state())
    assert summary.shadow_inactive_count == 2
    assert summary.shadow_active is False
    assert summary.monitoring_status is DailyCaptureMonitoringStatus.MONITORING_ATTENTION
    assert all(
        entry.status is TradingDayCaptureStatus.SHADOW_INACTIVE
        for entry in summary.entries
    )


def test_breach_flagged_day(tmp_path):
    strict = {"max_rank_delta": 0}
    from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
        ShadowComparisonPolicy,
    )

    summary = run_monitoring(
        tmp_path,
        expected_trading_days=[DAY_1],
        requests={DAY_1: request_for(DAY_1, legacy_scores=engine_scores(DAY_1))},
        comparison_policy=ShadowComparisonPolicy(max_rank_delta=0),
    )
    assert summary.breach_count == 1
    assert (
        summary.monitoring_status
        is DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED
    )
    assert "P8X_BREACH_CANDIDATE_PRESENT" in summary.reason_codes


def test_failed_day_does_not_abort_window(tmp_path):
    # DAY_2 rows carry a mismatched as_of_date -> capture fails, DAY_1 still captured
    bad = request_for(DAY_2).model_copy(update={"rows": rows_for(DAY_1)})
    summary = run_monitoring(
        tmp_path,
        expected_trading_days=[DAY_1, DAY_2],
        requests={DAY_1: request_for(DAY_1), DAY_2: bad},
    )
    statuses = _statuses(summary)
    assert statuses[DAY_1] is TradingDayCaptureStatus.CAPTURED
    assert statuses[DAY_2] is TradingDayCaptureStatus.FAILED
    assert summary.failed_count == 1
    assert "P8X_CAPTURE_FAILURE_PRESENT" in summary.reason_codes


def test_time_must_be_aware(tmp_path):
    with pytest.raises(CandidateDailyCaptureError, match="P8X_TIME_NOT_AWARE"):
        run_monitoring(tmp_path, now=datetime(2026, 7, 8, 9, 0))


def test_no_expected_days_rejected(tmp_path):
    with pytest.raises(
        CandidateDailyCaptureError, match="P8X_NO_EXPECTED_TRADING_DAYS"
    ):
        run_monitoring(tmp_path, expected_trading_days=[])


def test_duplicate_expected_day_rejected(tmp_path):
    with pytest.raises(CandidateDailyCaptureError, match="P8X_DUPLICATE_TRADING_DAY"):
        run_monitoring(tmp_path, expected_trading_days=[DAY_1, DAY_1])


def test_forbidden_requests(tmp_path):
    for kwarg, code in (
        ("candidate_selection_replacement_requested", "P8X_SELECTION_REPLACEMENT_FORBIDDEN"),
        ("adopted_ranking_authoritative_requested", "P8X_SELECTION_REPLACEMENT_FORBIDDEN"),
        ("rollback_execution_requested", "P8X_ROLLBACK_EXECUTION_FORBIDDEN"),
        ("target_order_path_requested", "P8X_TARGET_ORDER_PATH_FORBIDDEN"),
    ):
        with pytest.raises(CandidateDailyCaptureError, match=code):
            run_monitoring(tmp_path, **{kwarg: True})


def test_summary_binds_journal_lineage(tmp_path):
    state = shadow_active_state()
    summary = run_monitoring(tmp_path)
    assert summary.activation_transition_id == state.last_transition_id
    assert summary.adoption_id == state.adoption_id
    assert summary.plan_start_date == DAY_1
    assert summary.plan_end_date == DAY_2
