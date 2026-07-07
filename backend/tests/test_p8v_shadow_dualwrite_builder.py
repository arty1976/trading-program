from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    CandidateShadowDualwriteBuildError,
    build_shadow_daily_comparison_report,
    build_shadow_ranking_output_record,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputSide,
    ShadowComparisonPolicy,
    ShadowDailyComparisonStatus,
)
from backend.tests.p8v_fixtures import (
    BASE_SYMBOLS,
    DAY_1,
    DAY_2,
    P8V_NOW,
    adopted_record,
    divergent_adopted_record,
    dry_run_state,
    legacy_record,
    make_entries,
    shadow_active_state,
)


def _report(**kwargs):
    defaults = dict(
        legacy_record=legacy_record(),
        adopted_record=adopted_record(),
        journal_state=shadow_active_state(),
        now=P8V_NOW,
    )
    defaults.update(kwargs)
    return build_shadow_daily_comparison_report(**defaults)


def test_record_requires_shadow_active_journal():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_SHADOW_NOT_ACTIVE"):
        build_shadow_ranking_output_record(
            side=RankingOutputSide.LEGACY,
            as_of_date=DAY_1,
            entries=make_entries(BASE_SYMBOLS),
            journal_state=dry_run_state(),
            now=P8V_NOW,
        )


def test_record_requires_aware_time():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_TIME_NOT_AWARE"):
        build_shadow_ranking_output_record(
            side=RankingOutputSide.LEGACY,
            as_of_date=DAY_1,
            entries=make_entries(BASE_SYMBOLS),
            journal_state=shadow_active_state(),
            now=datetime(2026, 7, 7, 16, 0),
        )


def test_record_rejects_empty_entries():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_EMPTY_RANKING_OUTPUT"):
        build_shadow_ranking_output_record(
            side=RankingOutputSide.LEGACY,
            as_of_date=DAY_1,
            entries=[],
            journal_state=shadow_active_state(),
            now=P8V_NOW,
        )


def test_record_binds_activation_lineage():
    state = shadow_active_state()
    record = legacy_record()
    assert record.activation_transition_id == state.last_transition_id
    assert record.source_gate_id == state.source_gate_id
    assert record.adoption_id == state.adoption_id


def test_record_replacement_requests_forbidden():
    for kwarg in (
        "candidate_selection_replacement_requested",
        "adopted_ranking_authoritative_requested",
    ):
        with pytest.raises(
            CandidateShadowDualwriteBuildError,
            match="P8V_SELECTION_REPLACEMENT_FORBIDDEN",
        ):
            build_shadow_ranking_output_record(
                side=RankingOutputSide.LEGACY,
                as_of_date=DAY_1,
                entries=make_entries(BASE_SYMBOLS),
                journal_state=shadow_active_state(),
                now=P8V_NOW,
                **{kwarg: True},
            )
    with pytest.raises(
        CandidateShadowDualwriteBuildError, match="P8V_ROLLBACK_EXECUTION_FORBIDDEN"
    ):
        build_shadow_ranking_output_record(
            side=RankingOutputSide.LEGACY,
            as_of_date=DAY_1,
            entries=make_entries(BASE_SYMBOLS),
            journal_state=shadow_active_state(),
            now=P8V_NOW,
            rollback_execution_requested=True,
        )


def test_comparison_clean_metrics():
    report = _report()
    assert report.status is ShadowDailyComparisonStatus.SHADOW_COMPARED
    assert report.top_n_overlap_ratio == Decimal("0.9000")
    assert report.top_n_drift_ratio == Decimal("0.1000")
    assert report.common_symbol_count == 9
    assert report.legacy_only_count == 1
    assert report.adopted_only_count == 1
    assert report.churn_ratio is None
    assert "previous_adopted_record" in report.missing_inputs
    assert "P8V_NO_PREVIOUS_ADOPTED_RECORD" in report.reason_codes
    assert report.sector_shift_count == 0
    assert not report.breach_reason_codes


def test_comparison_breach_candidate_detection():
    report = _report(adopted_record=divergent_adopted_record())
    assert report.status is ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE
    assert "P8V_TOP_N_OVERLAP_BREACH_CANDIDATE" in report.breach_reason_codes
    assert "P8V_SECTOR_SHIFT_BREACH_CANDIDATE" in report.breach_reason_codes
    assert "P8V_OPERATOR_REVIEW_RECOMMENDED" in report.reason_codes
    # detection is evidence only: nothing becomes authoritative or executable
    assert report.candidate_selection_replacement_allowed is False
    assert report.rollback_execution_allowed is False


def test_comparison_churn_against_previous_adopted():
    previous = adopted_record(as_of_date=DAY_1)
    report = _report(
        legacy_record=legacy_record(as_of_date=DAY_2),
        adopted_record=divergent_adopted_record(as_of_date=DAY_2),
        previous_adopted_record=previous,
    )
    assert report.previous_adopted_record_id == previous.record_id
    assert report.churn_ratio == Decimal("0.7000")
    assert "P8V_CHURN_BREACH_CANDIDATE" in report.breach_reason_codes
    assert report.missing_inputs == []


def test_comparison_loose_policy_stays_compared():
    report = _report(
        adopted_record=divergent_adopted_record(),
        policy=ShadowComparisonPolicy(
            min_top_n_overlap_ratio=Decimal("0.1"),
            max_rank_delta=Decimal("100"),
            max_churn_ratio=Decimal("1"),
            max_sector_shift_count=10,
        ),
    )
    assert report.status is ShadowDailyComparisonStatus.SHADOW_COMPARED


def test_comparison_side_mismatch_rejected():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_SIDE_MISMATCH"):
        _report(adopted_record=legacy_record())
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_SIDE_MISMATCH"):
        _report(legacy_record=adopted_record())


def test_comparison_date_mismatch_rejected():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_DATE_MISMATCH"):
        _report(adopted_record=adopted_record(as_of_date=DAY_2))


def test_comparison_requires_shadow_active():
    with pytest.raises(CandidateShadowDualwriteBuildError, match="P8V_SHADOW_NOT_ACTIVE"):
        _report(journal_state=dry_run_state())


def test_comparison_previous_record_validation():
    with pytest.raises(
        CandidateShadowDualwriteBuildError, match="P8V_PREVIOUS_RECORD_INVALID"
    ):
        _report(previous_adopted_record=adopted_record(as_of_date=DAY_1))
    with pytest.raises(
        CandidateShadowDualwriteBuildError, match="P8V_PREVIOUS_RECORD_INVALID"
    ):
        _report(
            legacy_record=legacy_record(as_of_date=DAY_2),
            adopted_record=adopted_record(as_of_date=DAY_2),
            previous_adopted_record=legacy_record(as_of_date=DAY_1),
        )


def test_comparison_replacement_request_forbidden():
    with pytest.raises(
        CandidateShadowDualwriteBuildError, match="P8V_SELECTION_REPLACEMENT_FORBIDDEN"
    ):
        _report(candidate_selection_replacement_requested=True)
