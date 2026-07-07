from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION,
    RankingOutputEntry,
    RankingOutputSide,
    ShadowComparisonPolicy,
    ShadowDailyComparisonStatus,
    shadow_ranking_entries_fingerprint,
    shadow_ranking_output_fingerprint,
)
from backend.tests.p8v_fixtures import (
    BASE_SYMBOLS,
    adopted_record,
    legacy_record,
    make_entries,
)


def test_schema_version():
    assert CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION == "p8v.v1"
    assert {item.value for item in RankingOutputSide} == {"LEGACY", "ADOPTED_SHADOW"}
    assert {item.value for item in ShadowDailyComparisonStatus} == {
        "SHADOW_COMPARED",
        "SHADOW_BREACH_CANDIDATE",
    }


def test_policy_defaults():
    policy = ShadowComparisonPolicy()
    assert policy.top_n == 10
    assert policy.min_top_n_overlap_ratio == Decimal("0.75")
    assert policy.max_rank_delta == Decimal("10")
    assert policy.max_churn_ratio == Decimal("0.25")
    assert policy.max_sector_shift_count == 3


def test_record_id_binds_to_fingerprint():
    record = legacy_record()
    assert record.record_id == "CSRO-" + record.output_fingerprint[:24]
    assert shadow_ranking_output_fingerprint(record) == record.output_fingerprint
    assert (
        shadow_ranking_entries_fingerprint(record.entries) == record.ranking_fingerprint
    )


def test_record_flags_pinned_false():
    record = adopted_record()
    for field in (
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "ranking_application_allowed",
        "ranking_replacement_allowed",
        "rollback_execution_allowed",
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "submitted",
    ):
        assert getattr(record, field) is False, field
    assert record.network_calls == 0


def test_record_rejects_non_contiguous_ranks():
    record = legacy_record()
    payload = record.model_dump(mode="python")
    payload["entries"][1]["rank"] = 5
    with pytest.raises(ValidationError, match="contiguous rank"):
        type(record).model_validate(payload)


def test_record_rejects_duplicate_symbols():
    entries = make_entries(BASE_SYMBOLS)
    payload = legacy_record().model_dump(mode="python")
    payload["entries"][1]["symbol"] = payload["entries"][0]["symbol"]
    with pytest.raises(ValidationError, match="unique"):
        type(legacy_record()).model_validate(payload)
    assert len(entries) == 10


def test_record_rejects_tampered_entries():
    record = legacy_record()
    payload = record.model_dump(mode="python")
    payload["entries"][0]["score"] = Decimal("42")
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        type(record).model_validate(payload)


def test_entry_normalizes_and_rejects_blank():
    entry = RankingOutputEntry(
        symbol="  S001  ", rank=1, score=Decimal("1"), sector=" tech "
    )
    assert entry.symbol == "S001"
    assert entry.sector == "tech"
    with pytest.raises(ValidationError):
        RankingOutputEntry(symbol="   ", rank=1, score=Decimal("1"), sector="tech")
