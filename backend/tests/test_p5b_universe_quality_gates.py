from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.universe_builder import UniverseBuilder
from backend.data.universe_contracts import (
    UniverseUnusableError,
    assert_symbol_in_investable_universe,
    assert_universe_usable_for_factor_engine,
    assert_universe_usable_for_qwen_candidates,
    filter_factor_rows_to_universe,
)
from backend.data.universe_models import UniverseQualityStatus


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)


def _snapshot():
    return UniverseBuilder().build(
        listed_stocks=replay_collector_fixture(
            "krx-listed", FIXTURES / "krx_listed_stocks_sample.json"
        ),
        daily_prices=replay_collector_fixture(
            "krx-daily",
            FIXTURES / "krx_daily_prices_sample.json",
            target_date=AS_OF,
        ),
        disclosures=replay_collector_fixture(
            "dart-disclosures", FIXTURES / "dart_disclosures_sample.json"
        ),
        financials=replay_collector_fixture(
            "dart-financials", FIXTURES / "dart_financials_sample.json"
        ),
        as_of_date=AS_OF,
    )


def test_pass_universe_allows_factor_and_qwen_only_for_included_symbols():
    snapshot = _snapshot()
    assert_universe_usable_for_factor_engine(snapshot)
    assert_universe_usable_for_qwen_candidates(snapshot)
    assert_symbol_in_investable_universe(
        snapshot,
        "005930",
        consumer="qwen_candidates",
    )
    with pytest.raises(UniverseUnusableError, match="excluded"):
        assert_symbol_in_investable_universe(
            snapshot,
            "000660",
            consumer="qwen_candidates",
        )


def test_factor_rows_are_filtered_to_pass_universe():
    rows = [
        {"symbol": "005930", "momentum_score": 0.8},
        {"symbol": "000660", "momentum_score": 0.9},
    ]
    filtered = filter_factor_rows_to_universe(_snapshot(), rows)
    assert filtered == [{"symbol": "005930", "momentum_score": 0.8}]


def test_fail_and_warn_universes_are_blocked_before_downstream_calls():
    snapshot = _snapshot()
    failed = snapshot.model_copy(
        update={"quality_status": UniverseQualityStatus.FAIL, "errors": ["FAILED"]}
    )
    warned = snapshot.model_copy(
        update={"quality_status": UniverseQualityStatus.WARN, "warnings": ["WARN"]}
    )
    with pytest.raises(UniverseUnusableError):
        assert_universe_usable_for_factor_engine(failed)
    with pytest.raises(UniverseUnusableError, match="WARN"):
        assert_universe_usable_for_qwen_candidates(
            warned,
            trading_mode="live_auto",
        )
