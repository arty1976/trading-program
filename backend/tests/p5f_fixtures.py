from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.ai.candidate_evidence_builder import CandidateEvidenceBuilder
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.universe_builder import UniverseBuilder
from backend.strategy.target_weight_builder import TargetWeightBuilder
from backend.strategy.target_weight_models import StrategyPolicy


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


def collector_inputs():
    return {
        "listed_stocks": replay_collector_fixture(
            "krx-listed",
            FIXTURES / "krx_listed_stocks_sample.json",
        ),
        "daily_prices": replay_collector_fixture(
            "krx-daily",
            FIXTURES / "krx_daily_prices_sample.json",
            target_date=AS_OF,
        ),
        "disclosures": replay_collector_fixture(
            "dart-disclosures",
            FIXTURES / "dart_disclosures_sample.json",
        ),
        "financials": replay_collector_fixture(
            "dart-financials",
            FIXTURES / "dart_financials_sample.json",
        ),
    }


def p5f_target_snapshot():
    inputs = collector_inputs()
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


def valid_bridge_decision(snapshot=None):
    snapshot = snapshot or p5f_target_snapshot()
    proposal = snapshot.proposals[0]
    return {
        "symbol": proposal.symbol,
        "name": proposal.name,
        "strategy_id": snapshot.strategy_id,
        "decision": "BUY",
        "confidence": 0.95,
        "target_weight": float(proposal.target_weight),
        "max_order_value": 0,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": [proposal.source_reason_codes[0]],
        "risk_notes": [proposal.risk_notes[0]],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
        "reason_text": "Validated from P5F decision bridge fixture.",
        "lineage": snapshot.lineage.model_dump(mode="json"),
    }
