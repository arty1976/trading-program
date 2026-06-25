"""Focused pytest tests for P3-T04 Candidate Evidence Assembly.

Covers the task definition of done, failure paths, fail-closed behavior,
and trading safety invariants for the evidence assembly module.
No network calls. All tests are deterministic and repeatable.
"""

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


def _assemble_valid() -> EvidenceAssemblyResult:
    assembler = EvidenceAssembler(strategy_id="MOMENTUM")
    return assembler.assemble(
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


class TestValidAssembly:
    """Tests for valid evidence assembly producing VALID signal."""

    def test_valid_assembly_produces_valid_signal(self):
        result = _assemble_valid()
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
        result = _assemble_valid()
        assert result.output_fingerprint is not None
        assert len(result.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in result.output_fingerprint)

    def test_no_network_calls(self):
        result = _assemble_valid()
        assert result.network_calls == 0

    def test_assembled_at_is_timezone_aware(self):
        result = _assemble_valid()
        assert result.assembled_at.tzinfo is not None
        assert result.assembled_at.utcoffset() is not None

    def test_candidate_has_factor_scores(self):
        result = _assemble_valid()
        candidate = result.candidates[0]
        assert len(candidate.factor_scores) == 3
        factor_names = {fs.factor_name for fs in candidate.factor_scores}
        assert "value" in factor_names
        assert "momentum" in factor_names
        assert "quality" in factor_names

    def test_candidate_has_regime_evidence(self):
        result = _assemble_valid()
        candidate = result.candidates[0]
        assert candidate.regime.regime == "RISK_ON"
        assert candidate.regime.regime_score == Decimal("0.5")

    def test_candidate_has_universe_metadata(self):
        result = _assemble_valid()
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
        result = _assemble_valid()
        for candidate in result.candidates:
            assert candidate.lineage.evidence_output_fingerprint is not None
            assert candidate.lineage.evidence_output_fingerprint == result.output_fingerprint

    def test_candidates_sorted_by_rank(self):
        result = _assemble_valid()
        ranks = [c.rank for c in result.candidates]
        assert ranks == sorted(ranks)

    def test_strategy_id_propagated_to_candidates(self):
        result = _assemble_valid()
        for candidate in result.candidates:
            assert candidate.strategy_id == "MOMENTUM"

    def test_composite_score_preserved(self):
        result = _assemble_valid()
        assert result.candidates[0].composite_score == Decimal("0.85")
        assert result.candidates[1].composite_score == Decimal("0.72")

    def test_reason_codes_preserved(self):
        result = _assemble_valid()
        candidate = result.candidates[0]
        assert "VALUE_SCORE_HIGH" in candidate.reason_codes
        assert "POSITIVE_20D_MOMENTUM" in candidate.reason_codes

    def test_risk_notes_preserved(self):
        result = _assemble_valid()
        candidate = result.candidates[0]
        assert "NO_NEGATIVE_DISCLOSURE_DETECTED" in candidate.risk_notes

    def test_evidence_dict_populated(self):
        result = _assemble_valid()
        candidate = result.candidates[0]
        assert "composite_score" in candidate.evidence
        assert "factor_count" in candidate.evidence
        assert "universe_market" in candidate.evidence

    def test_assembler_rejects_empty_strategy_id(self):
        with pytest.raises(ValueError, match="strategy_id is required"):
            EvidenceAssembler(strategy_id="")

    def test_assembler_rejects_zero_max_candidates(self):
        with pytest.raises(ValueError, match="max_candidates must be at least 1"):
            EvidenceAssembler(strategy_id="MOM", max_candidates=0)


class TestFailClosedLineageMissing:
    """Fail-closed: missing upstream lineage produces NO_TRADE."""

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

    def test_invalid_universe_fingerprint_length_produces_no_trade(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint="short",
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


class TestFailClosedIncompleteEvidence:
    """Fail-closed: incomplete evidence produces NO_TRADE."""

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

    def test_no_trade_result_has_fail_status(self):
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
        assert result.status == EvidenceStatus.FAIL

    def test_candidate_missing_symbol_skipped(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "",
                    "rank": 1,
                    "composite_score": "0.9",
                    "factor_scores": {"value": "0.8"},
                    "reason_codes": ["TEST"],
                },
                {
                    "symbol": "005930",
                    "rank": 2,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                },
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates) == 1
        assert result.candidates[0].symbol == "005930"

    def test_candidate_invalid_rank_skipped(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 0,
                    "composite_score": "0.9",
                    "factor_scores": {"value": "0.8"},
                    "reason_codes": ["TEST"],
                },
                {
                    "symbol": "000660",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                },
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates) == 1
        assert result.candidates[0].symbol == "000660"

    def test_candidate_no_factor_scores_skipped(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.9",
                    "factor_scores": {},
                    "reason_codes": ["TEST"],
                },
                {
                    "symbol": "000660",
                    "rank": 2,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                },
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates) == 1
        assert result.candidates[0].symbol == "000660"


class TestContracts:
    """Tests for fail-closed validation contracts for downstream stages."""

    def test_assert_evidence_usable_for_target_weight_passes(self):
        result = _assemble_valid()
        assert_evidence_usable_for_target_weight(result)

    def test_assert_evidence_usable_for_ai_decision_bridge_passes(self):
        result = _assemble_valid()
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

    def test_assert_evidence_usable_rejects_no_trade_for_ai_bridge(self):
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
            assert_evidence_usable_for_ai_decision_bridge(result)

    def test_assert_candidate_evidence_has_lineage(self):
        result = _assemble_valid()
        for candidate in result.candidates:
            assert_candidate_evidence_has_lineage(candidate)

    def test_assert_evidence_usable_rejects_warnings_in_live_mode(self):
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
        result_with_warnings = result.model_copy(update={"warnings": ["test_warning"]})
        with pytest.raises(EvidenceUnusableError, match="warnings are blocked"):
            assert_evidence_usable_for_target_weight(
                result_with_warnings, trading_mode="live_auto"
            )


class TestModelValidation:
    """Tests for Pydantic model validation and safety invariants."""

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

    def test_evidence_lineage_rejects_short_fingerprint(self):
        with pytest.raises(Exception):
            EvidenceLineage(
                universe_snapshot_id="UNI-001",
                universe_output_fingerprint="a" * 63,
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

    def test_regime_evidence_rejects_empty_reason_codes(self):
        with pytest.raises(Exception):
            RegimeEvidence(
                regime="RISK_ON",
                regime_score=Decimal("0.5"),
                reason_codes=[],
            )

    def test_regime_evidence_rejects_score_out_of_range(self):
        with pytest.raises(Exception):
            RegimeEvidence(
                regime="RISK_ON",
                regime_score=Decimal("2.0"),
                reason_codes=["TEST"],
            )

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

    def test_candidate_evidence_requires_factor_scores(self):
        with pytest.raises(Exception):
            CandidateEvidence(
                symbol="005930",
                name="Test",
                strategy_id="MOM",
                rank=1,
                composite_score=Decimal("0.5"),
                factor_scores=[],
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

    def test_assembly_result_valid_requires_lineage(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.VALID,
                status=EvidenceStatus.PASS,
                candidates=[
                    CandidateEvidence(
                        symbol="005930",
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
                ],
                lineage=None,
                output_fingerprint="c" * 64,
                network_calls=0,
                assembled_at=NOW,
            )

    def test_assembly_result_valid_requires_output_fingerprint(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.VALID,
                status=EvidenceStatus.PASS,
                candidates=[
                    CandidateEvidence(
                        symbol="005930",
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
                ],
                lineage=EvidenceLineage(
                    universe_snapshot_id="UNI-001",
                    universe_output_fingerprint="a" * 64,
                    factor_snapshot_id="FAC-001",
                    factor_output_fingerprint="b" * 64,
                ),
                output_fingerprint=None,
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

    def test_factor_score_rejects_out_of_range_score(self):
        with pytest.raises(Exception):
            FactorScoreEvidence(
                factor_name="value",
                score=Decimal("1.5"),
            )

    def test_factor_score_rejects_negative_score(self):
        with pytest.raises(Exception):
            FactorScoreEvidence(
                factor_name="value",
                score=Decimal("-0.1"),
            )

    def test_universe_member_rejects_negative_close_price(self):
        with pytest.raises(Exception):
            UniverseMemberEvidence(
                symbol="005930",
                name="Test",
                market="KOSPI",
                close_price=Decimal("-1"),
            )

    def test_universe_member_rejects_negative_trading_value(self):
        with pytest.raises(Exception):
            UniverseMemberEvidence(
                symbol="005930",
                name="Test",
                market="KOSPI",
                trading_value=Decimal("-1"),
            )

    def test_candidate_evidence_normalizes_reason_codes(self):
        candidate = CandidateEvidence(
            symbol="005930",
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
            reason_codes=["test_code", "TEST_CODE", " another "],
            lineage=EvidenceLineage(
                universe_snapshot_id="UNI-001",
                universe_output_fingerprint="a" * 64,
                factor_snapshot_id="FAC-001",
                factor_output_fingerprint="b" * 64,
            ),
        )
        assert candidate.reason_codes == ["ANOTHER", "TEST_CODE"]

    def test_candidate_evidence_normalizes_risk_notes(self):
        candidate = CandidateEvidence(
            symbol="005930",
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
            risk_notes=["note_a", "NOTE_A", " note_b "],
            lineage=EvidenceLineage(
                universe_snapshot_id="UNI-001",
                universe_output_fingerprint="a" * 64,
                factor_snapshot_id="FAC-001",
                factor_output_fingerprint="b" * 64,
            ),
        )
        assert candidate.risk_notes == ["NOTE_A", "NOTE_B"]

    def test_universe_member_normalizes_risk_tags(self):
        member = UniverseMemberEvidence(
            symbol="005930",
            name="Test",
            market="KOSPI",
            risk_tags=["tag_a", "TAG_A", " tag_b "],
        )
        assert member.risk_tags == ["TAG_A", "TAG_B"]

    def test_evidence_lineage_allows_optional_regime_fields(self):
        lineage = EvidenceLineage(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint="a" * 64,
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
        )
        assert lineage.regime_snapshot_id is None
        assert lineage.regime_output_fingerprint is None
        assert lineage.evidence_output_fingerprint is None

    def test_evidence_lineage_accepts_regime_fields(self):
        lineage = EvidenceLineage(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint="a" * 64,
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            regime_snapshot_id="REG-001",
            regime_output_fingerprint="c" * 64,
        )
        assert lineage.regime_snapshot_id == "REG-001"
        assert lineage.regime_output_fingerprint == "c" * 64

    def test_evidence_lineage_rejects_extra_fields(self):
        with pytest.raises(Exception):
            EvidenceLineage(
                universe_snapshot_id="UNI-001",
                universe_output_fingerprint="a" * 64,
                factor_snapshot_id="FAC-001",
                factor_output_fingerprint="b" * 64,
                extra_field="not_allowed",
            )

    def test_candidate_evidence_rejects_extra_fields(self):
        with pytest.raises(Exception):
            CandidateEvidence(
                symbol="005930",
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
                extra_field="not_allowed",
            )


class TestDeterministicOutput:
    """Tests for deterministic output with fixed inputs."""

    def test_same_inputs_produce_same_fingerprint(self):
        result1 = _assemble_valid()
        result2 = _assemble_valid()
        assert result1.output_fingerprint == result2.output_fingerprint

    def test_different_strategy_id_produces_different_fingerprint(self):
        assembler1 = EvidenceAssembler(strategy_id="MOMENTUM")
        assembler2 = EvidenceAssembler(strategy_id="VALUE")
        result1 = assembler1.assemble(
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
        result2 = assembler2.assemble(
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
        assert result1.output_fingerprint != result2.output_fingerprint

    def test_different_candidates_produce_different_fingerprint(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result1 = assembler.assemble(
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
        result2 = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.90",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result1.output_fingerprint != result2.output_fingerprint


class TestFactorScoresFormat:
    """Tests for factor scores in both dict and list formats."""

    def test_factor_scores_as_list_format(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": [
                        {"factor_name": "value", "score": "0.7"},
                        {"factor_name": "momentum", "score": "0.8"},
                    ],
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates[0].factor_scores) == 2

    def test_factor_scores_as_dict_format(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7", "momentum": "0.8"},
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert len(result.candidates[0].factor_scores) == 2

    def test_factor_scores_with_evidence_and_reason_codes(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": [
                        {
                            "factor_name": "value",
                            "score": "0.7",
                            "reason_codes": ["VALUE_HIGH"],
                            "evidence": {"pe_ratio": "10.5"},
                        },
                    ],
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        fs = result.candidates[0].factor_scores[0]
        assert fs.factor_name == "value"
        assert fs.score == Decimal("0.7")
        assert "VALUE_HIGH" in fs.reason_codes
        assert fs.evidence == {"pe_ratio": "10.5"}


class TestRegimeVariations:
    """Tests for different regime classifications."""

    @pytest.mark.parametrize("regime,score", [
        ("RISK_ON", Decimal("0.5")),
        ("NEUTRAL", Decimal("0.0")),
        ("RISK_OFF", Decimal("-0.5")),
    ])
    def test_various_regimes_produce_valid(self, regime, score):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime=regime,
            regime_score=score,
            regime_reason_codes=["MARKET_REGIME_" + regime],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.candidates[0].regime.regime == regime
        assert result.candidates[0].regime.regime_score == score

    def test_regime_score_as_string(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score="0.5",
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.candidates[0].regime.regime_score == Decimal("0.5")

    def test_regime_score_as_float(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=_make_factor_candidates(),
            regime="RISK_ON",
            regime_score=0.5,
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.candidates[0].regime.regime_score == Decimal("0.5")

    def test_regime_evidence_dict_preserved(self):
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
            regime_evidence={"index_close": "2500", "breadth": "0.6"},
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.candidates[0].regime.evidence == {
            "index_close": "2500",
            "breadth": "0.6",
        }


class TestUniverseMemberEdgeCases:
    """Tests for universe member edge cases."""

    def test_universe_member_without_close_price(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "Samsung Electronics",
                    "market": "KOSPI",
                },
            ],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert result.candidates[0].universe_member.close_price is None
        assert result.candidates[0].universe_member.trading_value is None

    def test_universe_member_with_risk_tags(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "Samsung Electronics",
                    "market": "KOSPI",
                    "risk_tags": ["HIGH_VOLATILITY", "SMALL_CAP"],
                },
            ],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                    "reason_codes": ["TEST"],
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert "HIGH_VOLATILITY" in result.candidates[0].universe_member.risk_tags
        assert "SMALL_CAP" in result.candidates[0].universe_member.risk_tags

    def test_universe_member_with_empty_name_rejected(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "",
                    "market": "KOSPI",
                },
            ],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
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

    def test_universe_member_with_empty_market_rejected(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "Samsung",
                    "market": "",
                },
            ],
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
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


class TestDefaultReasonCodes:
    """Tests for default reason code assignment."""

    def test_default_reason_codes_when_none_provided(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=_make_universe_members(),
            factor_snapshot_id="FAC-001",
            factor_output_fingerprint="b" * 64,
            factor_candidates=[
                {
                    "symbol": "005930",
                    "rank": 1,
                    "composite_score": "0.85",
                    "factor_scores": {"value": "0.7"},
                }
            ],
            regime="RISK_ON",
            regime_score=Decimal("0.5"),
            regime_reason_codes=["MARKET_REGIME_RISK_ON"],
            now=NOW,
        )
        assert result.signal == EvidenceSignal.VALID
        assert "EVIDENCE_ASSEMBLED" in result.candidates[0].reason_codes


class TestEvidenceAssemblyResultModel:
    """Tests for EvidenceAssemblyResult model validation."""

    def test_valid_result_with_all_fields(self):
        result = _assemble_valid()
        assert result.signal == EvidenceSignal.VALID
        assert result.status == EvidenceStatus.PASS
        assert len(result.candidates) > 0
        assert result.lineage is not None
        assert result.output_fingerprint is not None
        assert result.network_calls == 0
        assert result.reason_codes == [EvidenceReasonCode.EVIDENCE_ASSEMBLED]
        assert result.warnings == []
        assert result.errors == []

    def test_no_trade_result_with_errors(self):
        assembler = EvidenceAssembler(strategy_id="MOMENTUM")
        result = assembler.assemble(
            universe_snapshot_id="UNI-001",
            universe_output_fingerprint=HEX64,
            universe_members=[
                {
                    "symbol": "005930",
                    "name": "Samsung",
                    "market": "KOSPI",
                },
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
        assert len(result.errors) > 0
        assert any("999999" in err for err in result.errors)

    def test_result_rejects_negative_network_calls(self):
        with pytest.raises(Exception):
            EvidenceAssemblyResult(
                signal=EvidenceSignal.NO_TRADE,
                status=EvidenceStatus.FAIL,
                reason="test",
                network_calls=-1,
                assembled_at=NOW,
            )
