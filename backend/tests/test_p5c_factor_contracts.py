from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_contracts import (
    FactorUnusableError,
    assert_factor_snapshot_usable_for_qwen_candidates,
    assert_symbol_has_factor_evidence,
    qwen_candidate_evidence_payload,
)
from backend.data.factor_engine import FactorEngine
from backend.data.factor_models import FactorQualityStatus, MarketRegime
from backend.data.universe_builder import UniverseBuilder


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)


def _inputs():
    return {
        "listed_stocks": replay_collector_fixture(
            "krx-listed", FIXTURES / "krx_listed_stocks_sample.json"
        ),
        "daily_prices": replay_collector_fixture(
            "krx-daily",
            FIXTURES / "krx_daily_prices_sample.json",
            target_date=AS_OF,
        ),
        "disclosures": replay_collector_fixture(
            "dart-disclosures", FIXTURES / "dart_disclosures_sample.json"
        ),
        "financials": replay_collector_fixture(
            "dart-financials", FIXTURES / "dart_financials_sample.json"
        ),
    }


def _universe():
    return UniverseBuilder().build(**_inputs(), as_of_date=AS_OF)


def _snapshot(*, universe=None, **market_overrides):
    inputs = _inputs()
    universe = universe or _universe()
    market = {
        "as_of_date": "2026-06-22",
        "index_close": "3200",
        "index_ma20": "3150",
        "index_ma60": "3000",
        "advancers": 600,
        "decliners": 300,
        "market_volatility": "0.015",
        "crisis_indicator": False,
    }
    market.update(market_overrides)
    return FactorEngine().build(
        universe=universe,
        daily_prices=inputs["daily_prices"],
        financials=inputs["financials"],
        price_history=[
            {
                "symbol": "005930",
                "trade_date": "2026-06-18",
                "close_price": "68000",
                "volume": 11000000,
                "trading_value": "748000000000",
            },
            {
                "symbol": "005930",
                "trade_date": "2026-06-19",
                "close_price": "69000",
                "volume": 11800000,
                "trading_value": "814200000000",
            },
            {
                "symbol": "005930",
                "trade_date": "2026-06-22",
                "close_price": "71000",
                "volume": 12500000,
                "trading_value": "884000000000",
            },
        ],
        factor_inputs=[
            {
                "symbol": "005930",
                "as_of_date": "2026-06-22",
                "market_cap": "420000000000000",
                "foreign_net_buy": "4000000000",
                "institution_net_buy": "3000000000",
            }
        ],
        market_regime_inputs=market,
        as_of_date=AS_OF,
    )


def test_pass_factor_snapshot_exports_qwen_candidate_evidence():
    universe = _universe()
    snapshot = _snapshot(universe=universe)
    assert_factor_snapshot_usable_for_qwen_candidates(snapshot, universe=universe)
    assert_symbol_has_factor_evidence(snapshot, "005930", universe=universe)
    payload = qwen_candidate_evidence_payload(snapshot, universe=universe)
    assert payload[0]["symbol"] == "005930"
    assert payload[0]["factor_snapshot_id"] == snapshot.snapshot_id
    assert payload[0]["universe_snapshot_id"] == snapshot.universe_snapshot_id


def test_factor_gate_blocks_fail_status_and_missing_symbol():
    snapshot = _snapshot()
    failed = snapshot.model_copy(
        update={"quality_status": FactorQualityStatus.FAIL, "errors": ["FAILED"]}
    )
    with pytest.raises(FactorUnusableError, match="FAIL"):
        assert_factor_snapshot_usable_for_qwen_candidates(failed)
    with pytest.raises(FactorUnusableError, match="no factor evidence"):
        assert_symbol_has_factor_evidence(snapshot, "000660")


def test_factor_gate_blocks_universe_lineage_mismatch():
    universe = _universe()
    snapshot = _snapshot(universe=universe)
    universe = universe.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(FactorUnusableError, match="fingerprint mismatch"):
        assert_factor_snapshot_usable_for_qwen_candidates(snapshot, universe=universe)


def test_crisis_regime_blocks_live_qwen_candidates_by_default():
    crisis = _snapshot(market_volatility="0.08")
    assert crisis.market_regime.regime is MarketRegime.CRISIS
    with pytest.raises(FactorUnusableError, match="CRISIS"):
        assert_factor_snapshot_usable_for_qwen_candidates(
            crisis,
            trading_mode="live_auto",
        )
    assert_factor_snapshot_usable_for_qwen_candidates(
        crisis,
        trading_mode="live_auto",
        allow_crisis_regime=True,
    )
