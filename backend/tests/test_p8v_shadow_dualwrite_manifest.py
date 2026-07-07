from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_daily_comparison_report,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    CandidateShadowDualwriteManifestError,
    find_previous_adopted_output,
    find_shadow_ranking_output,
    read_shadow_daily_comparisons,
    read_shadow_ranking_outputs,
    write_shadow_daily_comparison,
    write_shadow_ranking_output,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputSide,
)
from backend.tests.p8v_fixtures import (
    DAY_1,
    DAY_2,
    P8V_NOW,
    adopted_record,
    divergent_adopted_record,
    legacy_record,
    shadow_active_state,
)


def test_write_read_and_find(tmp_path):
    store = tmp_path / "store.jsonl"
    legacy = legacy_record()
    adopted = adopted_record()
    write_shadow_ranking_output(store, legacy)
    write_shadow_ranking_output(store, adopted)
    records = read_shadow_ranking_outputs(store)
    assert [record.record_id for record in records] == [
        legacy.record_id,
        adopted.record_id,
    ]
    found = find_shadow_ranking_output(
        store, as_of_date=DAY_1, side=RankingOutputSide.ADOPTED_SHADOW
    )
    assert found is not None and found.record_id == adopted.record_id
    assert (
        find_shadow_ranking_output(store, as_of_date=DAY_2, side=RankingOutputSide.LEGACY)
        is None
    )


def test_idempotent_rewrite(tmp_path):
    store = tmp_path / "store.jsonl"
    legacy = legacy_record()
    write_shadow_ranking_output(store, legacy)
    write_shadow_ranking_output(store, legacy)
    assert len(read_shadow_ranking_outputs(store)) == 1


def test_duplicate_day_side_rejected(tmp_path):
    store = tmp_path / "store.jsonl"
    write_shadow_ranking_output(store, adopted_record())
    with pytest.raises(
        CandidateShadowDualwriteManifestError, match="P8V_STORE_DUPLICATE_DAY_SIDE"
    ):
        write_shadow_ranking_output(store, divergent_adopted_record())


def test_previous_adopted_lookup(tmp_path):
    store = tmp_path / "store.jsonl"
    day1 = adopted_record(as_of_date=DAY_1)
    day2 = divergent_adopted_record(as_of_date=DAY_2)
    write_shadow_ranking_output(store, day1)
    write_shadow_ranking_output(store, day2)
    previous = find_previous_adopted_output(store, before_date=DAY_2)
    assert previous is not None and previous.record_id == day1.record_id
    assert find_previous_adopted_output(store, before_date=DAY_1) is None


def test_corrupt_store_rejected(tmp_path):
    store = tmp_path / "store.jsonl"
    store.write_text("{nope\n", encoding="utf-8")
    with pytest.raises(CandidateShadowDualwriteManifestError, match="P8V_STORE_CORRUPT"):
        read_shadow_ranking_outputs(store)


def test_tampered_store_row_rejected(tmp_path):
    store = tmp_path / "store.jsonl"
    write_shadow_ranking_output(store, legacy_record())
    document = json.loads(store.read_text(encoding="utf-8"))
    document["shadow_ranking_output"]["entry_count"] = 99
    store.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(CandidateShadowDualwriteManifestError, match="P8V_STORE_CORRUPT"):
        read_shadow_ranking_outputs(store)


def test_report_store_roundtrip_and_duplicate_day(tmp_path):
    reports = tmp_path / "reports.jsonl"
    report = build_shadow_daily_comparison_report(
        legacy_record=legacy_record(),
        adopted_record=adopted_record(),
        journal_state=shadow_active_state(),
        now=P8V_NOW,
    )
    write_shadow_daily_comparison(reports, report)
    write_shadow_daily_comparison(reports, report)  # idempotent
    stored = read_shadow_daily_comparisons(reports)
    assert len(stored) == 1 and stored[0].report_id == report.report_id
    other = build_shadow_daily_comparison_report(
        legacy_record=legacy_record(),
        adopted_record=divergent_adopted_record(),
        journal_state=shadow_active_state(),
        now=P8V_NOW,
    )
    with pytest.raises(
        CandidateShadowDualwriteManifestError, match="P8V_STORE_DUPLICATE_DAY_SIDE"
    ):
        write_shadow_daily_comparison(reports, other)
