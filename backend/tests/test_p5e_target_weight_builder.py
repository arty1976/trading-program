import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.candidate_evidence_builder import CandidateEvidenceBuilder
from backend.ai.candidate_evidence_models import (
    CandidateEvidenceStatus,
    MarketRegimeContext,
)
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.data.collectors.fixture_loader import replay_collector_fixture
from backend.data.factor_engine import FactorEngine
from backend.data.factor_models import MarketRegime
from backend.data.universe_builder import UniverseBuilder
from backend.strategy.target_weight_builder import (
    TargetWeightBuildError,
    TargetWeightBuilder,
)
from backend.strategy.target_weight_models import (
    AllocationReasonCode,
    PortfolioTargetStatus,
    SizingConstraint,
    StrategyPolicy,
    TARGET_WEIGHT_SCHEMA_VERSION,
    assert_target_weight_safe,
)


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


def _factor_snapshot(*, universe=None):
    inputs = _collector_inputs()
    universe = universe or _universe()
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
            "crisis_indicator": False,
        },
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def _packet():
    universe = _universe()
    factor = _factor_snapshot(universe=universe)
    return CandidateEvidenceBuilder(strategy_id="strategy-p5d").build(
        universe=universe,
        factor_snapshot=factor,
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def _builder(**constraint_overrides):
    constraints = SizingConstraint(**constraint_overrides)
    return TargetWeightBuilder(
        StrategyPolicy(strategy_id="strategy-p5e", constraints=constraints)
    )


def test_builder_creates_target_weight_evidence_without_orders():
    snapshot = _builder().build(packet=_packet(), as_of_date=AS_OF, now=FIXED_NOW)
    assert snapshot.status is PortfolioTargetStatus.PASS
    assert snapshot.schema_version == TARGET_WEIGHT_SCHEMA_VERSION
    assert snapshot.manifest.network_calls == 0
    assert snapshot.market_regime is MarketRegime.RISK_ON
    assert snapshot.target_weight_sum <= Decimal("0.90")
    assert snapshot.cash_weight >= Decimal("0.10")
    assert len(snapshot.proposals) == 1
    assert len(snapshot.decision_evidence) == 1

    proposal = snapshot.proposals[0]
    evidence = snapshot.decision_evidence[0]
    assert proposal.symbol == "005930"
    assert proposal.target_weight == Decimal("0.1500")
    assert proposal.maximum_target_weight == Decimal("0.1500")
    assert AllocationReasonCode.POSITION_MAX_WEIGHT_CAP in proposal.allocation_reason_codes
    assert evidence.purpose == "TARGET_WEIGHT_EVIDENCE"
    assert evidence.output_contract["validator"] == "AIDecisionValidator"
    assert evidence.output_contract["target_weight_max"] == Decimal("0.1500")

    serialized = json.dumps(snapshot.model_dump(mode="json")).lower()
    assert "broker_order_id" not in serialized
    assert "order_quantity" not in serialized
    assert "order_price" not in serialized
    assert "raw_qwen" not in serialized
    assert "api_key" not in serialized


def test_target_weight_evidence_is_ai_validator_compatible():
    snapshot = _builder().build(packet=_packet(), as_of_date=AS_OF, now=FIXED_NOW)
    proposal = snapshot.proposals[0]
    decision = {
        "symbol": proposal.symbol,
        "name": proposal.name,
        "decision": "BUY",
        "confidence": 0.95,
        "target_weight": float(proposal.target_weight),
        "max_order_value": 0,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": [proposal.source_reason_codes[0]],
        "risk_notes": [proposal.risk_notes[0]],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
        "reason_text": "Validated from P5E target-weight evidence.",
    }
    validator = AIDecisionValidator(
        settings=Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV=""),
        now_provider=lambda: FIXED_NOW,
    )
    result = validator.evaluate(decision, expected_symbol=proposal.symbol)
    assert result.status == "PASS"


def test_warn_or_fail_candidate_packet_blocks_target_weights():
    packet = _packet()
    warned = packet.model_copy(
        update={
            "status": CandidateEvidenceStatus.WARN,
            "warnings": ["UPSTREAM_WARNING"],
        }
    )
    with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
        _builder().build(packet=warned, as_of_date=AS_OF, now=FIXED_NOW)


def test_crisis_regime_blocks_new_target_weight_generation():
    packet = _packet()
    crisis_context = MarketRegimeContext(
        regime=MarketRegime.CRISIS,
        regime_score=Decimal("-1"),
        reason_codes=["DATA_ANOMALY_DEFENSIVE"],
        evidence={"regime_score": Decimal("-1")},
    )
    crisis_packet = packet.model_copy(update={"market_regime": crisis_context})
    with pytest.raises(TargetWeightBuildError, match="MARKET_REGIME_CRISIS"):
        _builder().build(packet=crisis_packet, as_of_date=AS_OF, now=FIXED_NOW)


def test_liquidity_cap_can_shrink_target_weight():
    snapshot = _builder(
        portfolio_value_krw=Decimal("1000000000000"),
        liquidity_cap_pct_of_trading_value=Decimal("0.001"),
    ).build(packet=_packet(), as_of_date=AS_OF, now=FIXED_NOW)
    proposal = snapshot.proposals[0]
    assert proposal.target_weight == Decimal("0.0008")
    assert AllocationReasonCode.LIQUIDITY_CAP_APPLIED in proposal.allocation_reason_codes
    assert snapshot.cash_weight == Decimal("0.9992")


def test_target_weight_fingerprint_is_deterministic_for_same_inputs():
    packet = _packet()
    first = _builder().build(packet=packet, as_of_date=AS_OF, now=FIXED_NOW)
    second = _builder().build(packet=packet, as_of_date=AS_OF, now=FIXED_NOW)
    assert first.snapshot_id == second.snapshot_id
    assert first.output_fingerprint == second.output_fingerprint


def test_target_weight_safe_rejects_secrets_raw_and_order_fields():
    with pytest.raises(ValueError, match="Sensitive field"):
        assert_target_weight_safe({"api_key": "sk-test"})
    with pytest.raises(ValueError, match="Raw data field"):
        assert_target_weight_safe({"raw_qwen_response": {"symbol": "005930"}})
    with pytest.raises(ValueError, match="Order field"):
        assert_target_weight_safe({"broker_order_id": "abc"})
