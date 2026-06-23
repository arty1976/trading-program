import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.candidate_evidence_builder import CandidateEvidenceBuilder
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.universe_builder import UniverseBuilder
from backend.strategy.target_weight_builder import TargetWeightBuilder
from backend.strategy.target_weight_manifest import write_portfolio_target_manifest
from backend.strategy.target_weight_models import StrategyPolicy


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


def _snapshot():
    inputs = {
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
    universe = UniverseBuilder().build(**inputs, as_of_date=AS_OF)
    factor = FactorEngine().build(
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
        now=FIXED_NOW,
    )
    packet = CandidateEvidenceBuilder(strategy_id="strategy-p5d").build(
        universe=universe,
        factor_snapshot=factor,
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )
    return TargetWeightBuilder(StrategyPolicy(strategy_id="strategy-p5e")).build(
        packet=packet,
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def test_manifest_is_append_only_secret_free_target_weight_evidence(tmp_path):
    snapshot = _snapshot()
    path = write_portfolio_target_manifest(snapshot, artifact_root=tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    serialized = json.dumps(payload).lower()
    assert payload["manifest"]["network_calls"] == 0
    assert payload["manifest"]["proposal_count"] == 1
    assert payload["proposals"][0]["symbol"] == "005930"
    assert payload["decision_evidence"][0]["purpose"] == "TARGET_WEIGHT_EVIDENCE"
    assert "api_key" not in serialized
    assert "token" not in serialized
    assert "account_no" not in serialized
    assert "raw_qwen" not in serialized
    assert "broker_order_id" not in serialized
    with pytest.raises(FileExistsError):
        write_portfolio_target_manifest(snapshot, artifact_root=tmp_path)
