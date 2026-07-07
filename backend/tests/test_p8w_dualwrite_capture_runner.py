from __future__ import annotations

from datetime import date, datetime

import pytest

from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    LegacyCaptureSource,
)
from backend.portfolio.factor_candidate_dualwrite_capture_runner import (
    CandidateDualwriteCaptureError,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    read_shadow_daily_comparisons,
    read_shadow_ranking_outputs,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputSide,
)
from backend.portfolio.factor_engine_adoption_hook import (
    adopted_composite_scores,
    legacy_composite_scores,
)
from backend.tests.p8w_fixtures import (
    P8W_AS_OF,
    capture_policy,
    capture_policy_fingerprint,
    capture_rows,
    dry_run_state,
    engine_legacy_scores,
    run_capture,
    shadow_active_state,
)


def test_capture_writes_both_sides_and_report(tmp_path):
    evidence, report = run_capture(tmp_path)
    stored = read_shadow_ranking_outputs(tmp_path / "store.jsonl")
    assert {record.side for record in stored} == {
        RankingOutputSide.LEGACY,
        RankingOutputSide.ADOPTED_SHADOW,
    }
    assert {record.record_id for record in stored} == {
        evidence.legacy_record_id,
        evidence.adopted_record_id,
    }
    reports = read_shadow_daily_comparisons(tmp_path / "reports.jsonl")
    assert len(reports) == 1 and reports[0].report_id == evidence.comparison_report_id
    assert report is not None and report.report_id == evidence.comparison_report_id
    assert evidence.legacy_capture_source is LegacyCaptureSource.P5C_COMPOSITE_PROXY
    assert "P8W_LEGACY_PROXY_USED" in evidence.reason_codes


def test_capture_rankings_match_hook_scores(tmp_path):
    rows = capture_rows()
    policy = capture_policy()
    _, _ = run_capture(tmp_path, rows=rows, policy=policy)
    stored = read_shadow_ranking_outputs(tmp_path / "store.jsonl")
    legacy = next(r for r in stored if r.side is RankingOutputSide.LEGACY)
    adopted = next(r for r in stored if r.side is RankingOutputSide.ADOPTED_SHADOW)
    legacy_scores = legacy_composite_scores(rows)
    adopted_scores = adopted_composite_scores(policy, rows)
    # entries sorted by (-score, symbol); scores must round-trip exactly
    for record, scores in ((legacy, legacy_scores), (adopted, adopted_scores)):
        expected = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        assert [(e.symbol, e.score) for e in record.entries] == expected


def test_capture_with_engine_output_scores(tmp_path):
    rows = capture_rows()
    scores = engine_legacy_scores(rows)
    evidence, _ = run_capture(tmp_path, legacy_scores=scores)
    assert evidence.legacy_capture_source is LegacyCaptureSource.P5C_ENGINE_OUTPUT
    assert "P8W_LEGACY_ENGINE_OUTPUT_CAPTURED" in evidence.reason_codes
    stored = read_shadow_ranking_outputs(tmp_path / "store.jsonl")
    legacy = next(r for r in stored if r.side is RankingOutputSide.LEGACY)
    # highest engine score gets rank 1
    top = max(scores.items(), key=lambda item: item[1])
    assert legacy.entries[0].symbol == top[0]


def test_capture_incomplete_engine_scores_rejected(tmp_path):
    rows = capture_rows()
    scores = engine_legacy_scores(rows)
    scores.pop(rows[0].symbol)
    with pytest.raises(
        CandidateDualwriteCaptureError, match="P8W_LEGACY_CAPTURE_INCOMPLETE"
    ):
        run_capture(tmp_path, legacy_scores=scores)


def test_capture_requires_shadow_active(tmp_path):
    with pytest.raises(CandidateDualwriteCaptureError, match="P8W_SHADOW_NOT_ACTIVE"):
        run_capture(tmp_path, journal_state=dry_run_state())


def test_capture_requires_aware_time(tmp_path):
    with pytest.raises(CandidateDualwriteCaptureError, match="P8W_TIME_NOT_AWARE"):
        run_capture(tmp_path, now=datetime(2026, 7, 7, 17, 0))


def test_capture_policy_fingerprint_binding(tmp_path):
    evidence, _ = run_capture(
        tmp_path, expected_policy_fingerprint=capture_policy_fingerprint()
    )
    assert evidence.policy_fingerprint == capture_policy_fingerprint()
    with pytest.raises(
        CandidateDualwriteCaptureError, match="P8W_POLICY_FINGERPRINT_MISMATCH"
    ):
        run_capture(
            tmp_path,
            store_path=tmp_path / "other.jsonl",
            expected_policy_fingerprint="0" * 64,
        )


def test_capture_row_date_mismatch_rejected(tmp_path):
    with pytest.raises(CandidateDualwriteCaptureError, match="P8W_ROW_DATE_MISMATCH"):
        run_capture(tmp_path, as_of_date=date(2026, 7, 4))


def test_capture_small_cross_section_rejected(tmp_path):
    with pytest.raises(
        CandidateDualwriteCaptureError, match="P8W_CROSS_SECTION_TOO_SMALL"
    ):
        run_capture(tmp_path, rows=capture_rows()[:1])


def test_capture_skip_compare(tmp_path):
    evidence, report = run_capture(tmp_path, run_compare=False)
    assert report is None
    assert evidence.comparison_report_id is None
    assert evidence.comparison_status is None
    assert "comparison_report" in evidence.missing_inputs
    assert "P8W_COMPARISON_SKIPPED" in evidence.reason_codes


def test_capture_forbidden_requests(tmp_path):
    for kwarg, code in (
        ("candidate_selection_replacement_requested", "P8W_SELECTION_REPLACEMENT_FORBIDDEN"),
        ("adopted_ranking_authoritative_requested", "P8W_SELECTION_REPLACEMENT_FORBIDDEN"),
        ("rollback_execution_requested", "P8W_ROLLBACK_EXECUTION_FORBIDDEN"),
        ("target_order_path_requested", "P8W_TARGET_ORDER_PATH_FORBIDDEN"),
    ):
        with pytest.raises(CandidateDualwriteCaptureError, match=code):
            run_capture(tmp_path, **{kwarg: True})


def test_capture_binds_journal_lineage(tmp_path):
    state = shadow_active_state()
    evidence, _ = run_capture(tmp_path)
    assert evidence.activation_transition_id == state.last_transition_id
    assert evidence.source_gate_id == state.source_gate_id
    assert evidence.adoption_id == state.adoption_id
    assert evidence.as_of_date == P8W_AS_OF
