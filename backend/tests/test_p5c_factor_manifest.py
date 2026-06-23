import json
from datetime import date
from pathlib import Path

import pytest

from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.factor_manifest import write_factor_manifest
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


def _build():
    inputs = _inputs()
    universe = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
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
        market_regime_inputs={
            "as_of_date": "2026-06-22",
            "index_close": "3200",
            "index_ma20": "3150",
            "index_ma60": "3000",
            "advancers": 600,
            "decliners": 300,
            "market_volatility": "0.015",
        },
        as_of_date=AS_OF,
    )


def test_factor_manifest_is_append_only_secret_free_evidence(tmp_path):
    snapshot = _build()
    path = write_factor_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["network_calls"] == 0
    assert payload["manifest"]["candidate_count"] == 1
    assert payload["candidates"][0]["symbol"] == "005930"
    assert payload["market_regime"]["regime"] == "RISK_ON"
    assert "api_key" not in serialized
    assert "token" not in serialized
    assert "account_no" not in serialized
    with pytest.raises(FileExistsError):
        write_factor_manifest(snapshot, artifact_root=tmp_path)
