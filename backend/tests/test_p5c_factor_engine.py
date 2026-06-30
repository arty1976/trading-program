from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine, FactorInputError
from backend.data.factor_models import (
    FactorName,
    FactorQualityStatus,
    FactorReasonCode,
    MarketRegime,
)
from backend.data.universe_builder import UniverseBuilder
from backend.data.universe_models import UniverseQualityStatus


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)


def _collector_inputs():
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
    return UniverseBuilder().build(**_collector_inputs(), as_of_date=AS_OF)


def _price_history():
    return [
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
        {
            "symbol": "000660",
            "trade_date": "2026-06-22",
            "close_price": "224000",
            "volume": 4200000,
            "trading_value": "935000000000",
        },
    ]


def _factor_inputs():
    return [
        {
            "symbol": "005930",
            "as_of_date": "2026-06-22",
            "market_cap": "420000000000000",
            "foreign_net_buy": "4000000000",
            "institution_net_buy": "3000000000",
        },
        {
            "symbol": "000660",
            "as_of_date": "2026-06-22",
            "market_cap": "160000000000000",
            "foreign_net_buy": "-1000000000",
            "institution_net_buy": "0",
        },
    ]


def _market_regime_inputs(**overrides):
    payload = {
        "as_of_date": "2026-06-22",
        "index_close": "3200",
        "index_ma20": "3150",
        "index_ma60": "3000",
        "advancers": 600,
        "decliners": 300,
        "market_volatility": "0.015",
        "crisis_indicator": False,
    }
    payload.update(overrides)
    return payload


def _build(**overrides):
    inputs = _collector_inputs()
    payload = {
        "universe": _universe(),
        "daily_prices": inputs["daily_prices"],
        "financials": inputs["financials"],
        "price_history": _price_history(),
        "factor_inputs": _factor_inputs(),
        "market_regime_inputs": _market_regime_inputs(),
        "as_of_date": AS_OF,
    }
    payload.update(overrides)
    return FactorEngine().build(**payload)


def test_factor_engine_builds_pass_snapshot_from_pass_universe_only():
    snapshot = _build()
    assert snapshot.quality_status is FactorQualityStatus.PASS
    assert snapshot.symbols == ["005930"]
    assert len(snapshot.scores) == len(FactorName)
    assert {score.factor for score in snapshot.scores} == set(FactorName)
    assert snapshot.market_regime.regime is MarketRegime.RISK_ON
    assert snapshot.candidates[0].symbol == "005930"
    assert snapshot.candidates[0].rank == 1
    assert FactorReasonCode.MOMENTUM_POSITIVE in snapshot.candidates[0].reason_codes
    assert snapshot.manifest.universe_snapshot_id == snapshot.universe_snapshot_id
    assert snapshot.manifest.network_calls == 0


def test_factor_outputs_keep_reason_codes_and_evidence_for_qwen():
    snapshot = _build()
    by_factor = {score.factor: score for score in snapshot.scores}
    assert str(by_factor[FactorName.VALUE].evidence["market_cap"]) == "420000000000000"
    assert by_factor[FactorName.MOMENTUM].evidence["period_return"] > 0
    assert by_factor[FactorName.QUALITY].reason_codes
    assert by_factor[FactorName.LOW_VOLATILITY].evidence["daily_return_volatility"] >= 0
    assert by_factor[FactorName.LIQUIDITY].evidence["average_trading_value"] > 0
    assert by_factor[FactorName.TRADING_VALUE_FLOW].evidence["flow_ratio"] > 0
    assert snapshot.candidates[0].factor_scores.keys() == set(FactorName)


def test_universe_warn_or_fail_blocks_factor_calculation():
    universe = _universe().model_copy(
        update={
            "quality_status": UniverseQualityStatus.WARN,
            "warnings": ["SOURCE_WARNING"],
        }
    )
    with pytest.raises(FactorInputError, match="UNIVERSE_NOT_PASS"):
        _build(universe=universe)


def test_missing_or_stale_price_history_fails_closed():
    with pytest.raises(FactorInputError, match="PRICE_HISTORY_MISSING"):
        _build(price_history=[])

    stale_history = _price_history()
    stale_history[2]["trade_date"] = "2026-06-21"
    with pytest.raises(FactorInputError, match="PRICE_HISTORY_STALE"):
        _build(price_history=stale_history)


def test_abnormal_price_volume_and_financial_gap_fail_closed():
    inputs = _collector_inputs()
    daily = inputs["daily_prices"].model_copy(deep=True)
    daily.records[0]["volume"] = 0
    with pytest.raises(FactorInputError, match="VOLUME_FIELD_INVALID"):
        _build(daily_prices=daily)

    financials = inputs["financials"].model_copy(deep=True)
    financials.records[0]["net_income"] = None
    with pytest.raises(FactorInputError, match="FINANCIAL_FIELD_MISSING"):
        _build(financials=financials)


def test_missing_factor_input_and_stale_market_regime_fail_closed():
    with pytest.raises(FactorInputError, match="FACTOR_INPUT_MISSING"):
        _build(factor_inputs=[])

    with pytest.raises(FactorInputError, match="FACTOR_INPUT_STALE"):
        _build(market_regime_inputs=_market_regime_inputs(as_of_date="2026-06-21"))


def test_p5c_forbids_network_backed_inputs_by_default():
    inputs = _collector_inputs()
    daily = inputs["daily_prices"].model_copy(update={"network_calls": 1})
    with pytest.raises(FactorInputError, match="FACTOR_INPUT_NETWORK_FORBIDDEN"):
        _build(daily_prices=daily)


def test_market_regime_classifies_risk_off_and_crisis():
    risk_off = _build(
        market_regime_inputs=_market_regime_inputs(
            index_close="2800",
            index_ma20="3100",
            index_ma60="3200",
            advancers=200,
            decliners=800,
        )
    )
    assert risk_off.market_regime.regime is MarketRegime.RISK_OFF

    crisis = _build(market_regime_inputs=_market_regime_inputs(market_volatility="0.08"))
    assert crisis.market_regime.regime is MarketRegime.CRISIS


def test_factor_output_fingerprint_is_deterministic_for_same_inputs():
    first = _build()
    second = _build()
    assert first.snapshot_id == second.snapshot_id
    assert first.output_fingerprint == second.output_fingerprint
