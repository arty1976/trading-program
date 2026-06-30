import json
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.candidate_evidence_builder import (
    CandidateEvidenceBuildError,
    CandidateEvidenceBuilder,
)
from backend.ai.candidate_evidence_models import (
    CANDIDATE_EVIDENCE_SCHEMA_VERSION,
    CandidateEvidenceStatus,
)
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.factor_models import FactorQualityStatus, MarketRegime
from backend.data.universe_builder import UniverseBuilder
from backend.data.universe_models import UniverseQualityStatus


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/collectors"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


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


def _factor_snapshot(*, universe=None, **market_overrides):
    inputs = _collector_inputs()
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
        now=FIXED_NOW,
    )


def _packet(*, universe=None, factor_snapshot=None):
    universe = universe or _universe()
    factor_snapshot = factor_snapshot or _factor_snapshot(universe=universe)
    return CandidateEvidenceBuilder(strategy_id="strategy-p5d").build(
        universe=universe,
        factor_snapshot=factor_snapshot,
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def test_builder_creates_qwen_safe_packet_from_pass_universe_and_factor():
    packet = _packet()
    assert packet.status is CandidateEvidenceStatus.PASS
    assert packet.schema_version == CANDIDATE_EVIDENCE_SCHEMA_VERSION
    assert packet.manifest.network_calls == 0
    assert len(packet.items) == 1
    assert len(packet.qwen_inputs) == 1
    item = packet.items[0]
    qwen_input = packet.qwen_inputs[0]
    assert item.symbol == "005930"
    assert item.strategy_id == "strategy-p5d"
    assert item.rank == 1
    assert item.reason_codes
    assert "POSITIVE_20D_MOMENTUM" in item.reason_codes
    assert "MARKET_REGIME_RISK_ON" in item.reason_codes
    assert "NO_NEGATIVE_DISCLOSURE_DETECTED" in item.risk_notes
    assert item.lineage.universe_output_fingerprint == packet.lineage.universe_output_fingerprint
    assert item.lineage.factor_output_fingerprint == packet.lineage.factor_output_fingerprint
    assert qwen_input.purpose == "QWEN_DECISION_EVIDENCE"
    assert qwen_input.output_contract["validator"] == "AIDecisionValidator"


def test_packet_contains_no_raw_or_secret_material():
    serialized = json.dumps(_packet().model_dump(mode="json")).lower()
    forbidden_terms = [
        "api_key",
        "account_no",
        "account_number",
        "token",
        "raw_collector",
        "raw_qwen",
        "raw_response",
    ]
    assert all(term not in serialized for term in forbidden_terms)


def test_qwen_decision_input_contract_is_ai_validator_compatible():
    packet = _packet()
    item = packet.items[0]
    decision = {
        "symbol": item.symbol,
        "name": item.name,
        "decision": "HOLD",
        "confidence": 0.95,
        "target_weight": 0.0,
        "max_order_value": 0,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": [item.reason_codes[0]],
        "risk_notes": [item.risk_notes[0]],
        "invalidate_if": [item.invalidate_if[0]],
        "reason_text": "Validated from P5D candidate evidence packet.",
    }
    validator = AIDecisionValidator(
        settings=Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV=""),
        now_provider=lambda: FIXED_NOW,
    )
    result = validator.evaluate(decision, expected_symbol=item.symbol)
    assert result.status == "PASS"


def test_warn_fail_universe_or_factor_blocks_candidate_evidence():
    universe = _universe()
    warned_universe = universe.model_copy(
        update={
            "quality_status": UniverseQualityStatus.WARN,
            "warnings": ["SOURCE_WARNING"],
        }
    )
    factor = _factor_snapshot(universe=universe)
    with pytest.raises(CandidateEvidenceBuildError, match="UNIVERSE_NOT_PASS"):
        _packet(universe=warned_universe, factor_snapshot=factor)

    warned_factor = factor.model_copy(
        update={
            "quality_status": FactorQualityStatus.WARN,
            "warnings": ["FACTOR_WARNING"],
        }
    )
    with pytest.raises(CandidateEvidenceBuildError, match="FACTOR_NOT_PASS"):
        _packet(universe=universe, factor_snapshot=warned_factor)


def test_crisis_market_regime_blocks_candidate_evidence_even_in_dry_run():
    universe = _universe()
    crisis_factor = _factor_snapshot(universe=universe, market_volatility="0.08")
    assert crisis_factor.market_regime.regime is MarketRegime.CRISIS
    with pytest.raises(CandidateEvidenceBuildError, match="MARKET_REGIME_CRISIS"):
        _packet(universe=universe, factor_snapshot=crisis_factor)


def test_packet_output_fingerprint_is_deterministic_for_same_inputs():
    universe = _universe()
    factor = _factor_snapshot(universe=universe)
    first = _packet(universe=universe, factor_snapshot=factor)
    second = _packet(universe=universe, factor_snapshot=factor)
    assert first.packet_id == second.packet_id
    assert first.output_fingerprint == second.output_fingerprint
