from __future__ import annotations

from backend.data.factor_models import FactorName
from backend.portfolio.factor_candidate_adoption_adapter import (
    adapt_p5c_candidates_to_hook_rows,
)
from backend.tests.p8n_fixtures import P8M_AS_OF, p5c_candidates, sector_map


def test_p5c_adapter_maps_candidate_factor_scores_to_p8m_hook_rows():
    candidates = p5c_candidates()
    adapted = adapt_p5c_candidates_to_hook_rows(
        candidates,
        as_of_date=P8M_AS_OF,
        sector_by_symbol=sector_map(),
    )
    by_symbol = {row.symbol: row for row in adapted.rows}
    source = candidates[-1]
    row = by_symbol[source.symbol]
    assert row.value == source.factor_scores[FactorName.VALUE]
    assert row.quality == source.factor_scores[FactorName.QUALITY]
    assert row.flow == source.factor_scores[FactorName.TRADING_VALUE_FLOW]
    assert adapted.legacy_scores[source.symbol] == source.composite_score
    assert row.sector == sector_map()[source.symbol]


def test_adapter_fingerprint_is_order_independent():
    candidates = p5c_candidates()
    first = adapt_p5c_candidates_to_hook_rows(
        candidates, as_of_date=P8M_AS_OF
    )
    second = adapt_p5c_candidates_to_hook_rows(
        list(reversed(candidates)), as_of_date=P8M_AS_OF
    )
    assert first.input_fingerprint == second.input_fingerprint


def test_adapter_counts_missing_factor_without_mutating_legacy_score():
    candidates = p5c_candidates()
    missing_scores = dict(candidates[0].factor_scores)
    missing_scores.pop(FactorName.TRADING_VALUE_FLOW)
    candidates[0] = candidates[0].model_copy(update={"factor_scores": missing_scores})
    adapted = adapt_p5c_candidates_to_hook_rows(candidates, as_of_date=P8M_AS_OF)
    assert adapted.missing_factor_count_by_symbol[candidates[0].symbol] == 1
    assert adapted.legacy_scores[candidates[0].symbol] == candidates[0].composite_score
