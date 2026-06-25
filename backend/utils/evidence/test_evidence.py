"""Tests for P3-T04 Candidate Evidence Assembly."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.utils.evidence.builder import EvidenceAssembler, EvidenceAssemblyError
from backend.utils.evidence.contracts import (
    EvidenceUnusableError,
    assert_candidate_evidence_has_lineage,
    assert_evidence_usable_for_ai_decision_bridge,
    assert_evidence_usable_for_target_weight,
)
from backend.utils.evidence.models import (
    EVIDENCE_SCHEMA_VERSION,
    CandidateEvidence,
    EvidenceAssemblyResult,
    EvidenceLineage,
    EvidenceReasonCode,
    EvidenceSignal,
    EvidenceStatus,
    FactorScoreEvidence,
    RegimeEvidence,
    UniverseMemberEvidence,
)


KST = ZoneInfo("Asia/Seoul")
HEX64 = "a" * 64
NOW = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)


def _make_universe_members() -> list[dict]:
    return [
        {
            "symbol": "005930",
            "name": "Samsung Electronics",
            "market": "KOSPI",
            "close_price": "70000",
            "trading_value": "70000000000",
            "risk_tags": [],
        },
        {
            "symbol": "000660",
            "name": "SK Hynix",
            "market": "KOSPI",
            "close_price": "120000",
            "trading_value": "60000000000",
            "risk_tags": [],
        },
    ]


def _make_factor_candidates() -> list[dict]:
    return [
        {
            "symbol": "005930",
            "rank": 1,
            "composite_score": "0.85",
            "factor_scores": {
                "value": "0.7",
                "momentum": "0.8",
                "quality": "0.75",
            },
            "reason_codes": ["VALUE_SCORE_HIGH", "POSITIVE_20D_MOMENTUM"],
            "risk_notes": ["NO_NEGATIVE_DISCLOSURE_DETECTED"],
        },
        {
            "symbol": "000660",
            "rank": 2,
            "composite_score": "0.72",
            "factor_scores": {
                "value": "0.6",
                "momentum": "0.65",
                "quality": "0.7",
            },
            "reason_codes": ["QUALITY_SCORE_HIGH"],
            "risk_notes": [],
        },
    ]


class TestEvidenceAssemblerValid:
    """Tests for valid evidence assembly."""

    def test_valid_assembly_produces_valid_signal(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.status == EvidenceStatus.PASS
        assert len(result.candidates) == 2
        assert result.candidates[0].symbol == "005930"
        assert result.candidates[1].symbol == "000660"

    def test_assembly_carries_lineage_fingerprints(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            regime_snapshot_id="REG-001",
            regime_output_fingerprint="c" * 64,
            now=NOW,
        )
        assert result.lineage is not None
        assert result.lineage.universe_snapshot_id == "UNI-001"
        assert result.lineage.universe_output_fingerprint == HEX64
        assert result.lineage.factor_snapshot_id == "FAC-001"
        assert result.lineage.factor_output_fingerprint == "b" * 64
        assert result.lineage.regime_snapshot_id == "REG-001"
        assert result.lineage.regime_output_fingerprint == "c" * 64
        assert result.lineage.evidence_output_fingerprint == result.output_fingerprint

    def test_output_fingerprint_is_sha256(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.output_fingerprint is not None
        assert len(result.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in result.output_fingerprint)

    def test_no_network_calls(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.network_calls == 0

    def test_assembled_at_is_timezone_aware(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.assembled_at.tzinfo is not None
        assert result.assembled_at.utcoffset() is not None

    def test_candidate_has_factor_scores(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        candidate = result.candidates[0]
        assert len(candidate.factor_scores) == 3
        factor_names = {fs.factor_name for fs in candidate.factor_scores}
        assert "value" in factor_names
        assert "momentum" in factor_names
        assert "quality" in factor_names

    def test_candidate_has_regime_evidence(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        candidate = result.candidates[0]
        assert candidate.regime.regime == "RISK_ON"
        assert candidate.regime.regime_score == Decimal("0.5")

    def test_candidate_has_universe_metadata(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        candidate = result.candidates[0]
        assert candidate.universe_member.symbol == "005930"
        assert candidate.universe_member.name == "Samsung Electronics"
        assert candidate.universe_member.market == "KOSPI"
        assert candidate.universe_member.close_price == Decimal("70000")

    def test_max_candidates_limits_output(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM", max_candidates=1)
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates) == 1
        assert result.candidates[0].symbol == "005930"

    def test_candidate_lineage_has_evidence_fingerprint(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        for candidate in result.candidates:
            assert candidate.lineage.evidence_output_fingerprint is not None
            assert candidate.lineage.evidence_output_fingerprint == result.output_fingerprint


class TestEvidenceAssemblerFailClosed:
    """Tests for fail-closed behavior."""

    def test_missing_universe_snapshot_id_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.LINEAGE_MISSING in result.reason_codes

    def test_missing_universe_fingerprint_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint="",
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.LINEAGE_MISSING in result.reason_codes

    def test_missing_factor_snapshot_id_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.LINEAGE_MISSING in result.reason_codes

    def test_missing_factor_fingerprint_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="",
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.LINEAGE_MISSING in result.reason_codes

    def test_no_universe_members_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.UNIVERSE_NOT_PASS in result.reason_codes

    def test_no_factor_candidates_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.NO_CANDIDATES in result.reason_codes

    def test_candidate_not_in_universe_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "Samsung Electronics",
                    "market": "KOSPI",
                }
            ],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "999999",
                    "rank": 1,
                    "composite_score": "0.9",
                    "factor_scores": {"value": "0.8"},
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.NO_CANDIDATES in result.reason_codes

    def test_no_trade_result_has_reason(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert result.reason is not None
        assert len(result.reason) > 0

    def test_no_trade_result_has_zero_network_calls(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.network_calls == 0

    def test_invalid_regime_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.NO_TRADE
        assert EvidenceReasonCode.REGIME_NOT_PASS in result.reason_codes


class TestEvidenceContracts:
    """Tests for fail-closed validation contracts."""

    def test_assert_evidence_usable_for_target_weight_passes(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert_evidence_usable_for_target_weight(result)

    def test_assert_evidence_usable_for_ai_decision_bridge_passes(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert_evidence_usable_for_ai_decision_bridge(result)

    def test_assert_evidence_usable_rejects_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        with pytest.raises(EvidenceUnusableError):
            assert_evidence_usable_for_target_weight(result)

    def test_assert_candidate_evidence_has_lineage(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        for candidate in result.candidates:
            assert_candidate_evidence_has_lineage(candidate)


class TestEvidenceModels:
    """Tests for evidence models."""

    def test_evidence_signal_values(self):
        assert EvidenceSignal.VALID == "VALID"
        assert EvidenceSignal.NO_TRADE == "NO_TRADE"

    def test_evidence_status_values(self):
        assert EvidenceStatus.PASS == "PASS"
        assert EvidenceStatus.WARN == "WARN"
        assert EvidenceStatus.FAIL == "FAIL"

    def test_evidence_lineage_fingerprint_pattern(self):
        lineage = EvidenceLineage(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint="a" * 64,
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
        )
        assert lineage.universe_output_fingerprint == "a" * 64
        assert lineage.factor_output_fingerprint == "b" * 64

    def test_evidence_lineage_rejects_invalid_fingerprint(self):
        with pytest.raises(Exception):
            EvidenceLineage(
                universe_snapshot_id="UNI-001",
                universe_output_fingerprint="invalid",
                factor_snapshot_id="FAC-001",
                factor_output_fingerprint="b" * 64,
            )

    def test_regime_evidence_normalizes_reason_codes(self):
        regime = RegimeEvidence(
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            reason_codes=["market_regime_risk_on", "MARKET_REGIME_RISK_ON", " test "],
        )
        assert regime.reason_codes == ["MARKET_REGIME_RISK_ON", "TEST"]

    def test_candidate_evidence_validates_symbol_pattern(self):
        with pytest.raises(Exception):
            CandidateEvidence(
                symbol="invalid",
                name="Test",
                strategy_id="MOM",
                rank=1,
                composite_score=Decimal("0.5"),
                factor_scores=[
                    FactorScoreEvidence(
                        factor_name="value",
                        score=Decimal("0.7"),
                    )
                ],
                regime=RegimeEvidence(
                    regime="RISK_ON",
                    regime_score=Decimal("0.5"),
                    reason_codes=["TEST"],
                ),
                universe_member=UniverseMemberEvidence(
                    symbol="005930",
                    name="Test",
                    market="KOSPI",
                ),
                reason_codes=["TEST"],
                lineage=EvidenceLineage(
                    universe_snapshot_id="UNI-001",
                    universe_output_fingerprint="a" * 64,
                    factor_snapshot_id="FAC-001",
                    factor_output_fingerprint="b" * 64,
                ),
            )

    def test_assembly_result_rejects_nonzero_network_calls(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.NO_TRADE,
                status=EvidenceStatus.FAIL,
                reason="test",
                network_calls=1,
                assembled_at=NOW,
            )

    def test_assembly_result_requires_reason_for_no_trade(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.NO_TRADE,
                status=EvidenceStatus.FAIL,
                reason=None,
                network_calls=0,
                assembled_at=NOW,
            )

    def test_assembly_result_valid_requires_candidates(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.VALID,
                status=EvidenceStatus.PASS,
                candidates=[],
                lineage=EvidenceLineage(
                    universe_snapshot_id="UNI-001",
                    universe_output_fingerprint="a" * 64,
                    factor_snapshot_id="FAC-001",
                    factor_output_fingerprint="b" * 64,
                ),
                output_fingerprint="c" * 64,
                network_calls=0,
                assembled_at=NOW,
            )

    def test_assembly_result_rejects_naive_datetime(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.NO_TRADE,
                status=EvidenceStatus.FAIL,
                reason="test",
                network_calls=0,
                assembled_at=datetime(2024, 1, 1),
            )

    def test_schema_version(self):
        assert EVIDENCE_SCHEMA_VERSION == "p3t04.v1"
