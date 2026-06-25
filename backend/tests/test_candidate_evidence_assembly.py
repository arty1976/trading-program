"""Tests for P5E Candidate Evidence Assembly.

Tests the CandidateEvidenceBuilder which combines factor scores, regime
classification, and universe metadata into a structured CandidateEvidencePacket.
Evidence includes lineage fingerprint from all upstream stages. No network calls.
Evidence schema is compatible with Target Weight and AI Decision Bridge inputs.
Fail-closed: missing upstream lineage or incomplete evidence produces NO_TRADE.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.ai.candidate_evidence_builder import (
    CandidateEvidenceBuilder,
    CandidateEvidenceBuildError,
)
from backend.ai.candidate_evidence_models import (
    CandidateEvidenceBlockCode,
    CandidateEvidencePacket,
    CandidateEvidenceStatus,
    LineageFingerprint,
    assert_safe_evidence,
)
from backend.data.factor_models import (
    CandidateFactorEvidence,
    FactorBuildManifest,
    FactorName,
    FactorPolicy,
    FactorQualityStatus,
    FactorReasonCode,
    FactorScore,
    FactorSnapshot,
    MarketRegime,
    MarketRegimeSnapshot,
)
from backend.data.universe_models import (
    UniverseBuildManifest,
    UniverseMember,
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
    UniverseSnapshot,
)
from backend.strategy.target_weight_builder import (
    TargetWeightBuilder,
)
from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    StrategyPolicy,
)


KST = ZoneInfo("Asia/Seoul")
AS_OF_DATE = date(2024, 6, 15)
NOW = datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST)

HEX64_A = "a" * 64
HEX64_B = "b" * 64
HEX64_C = "c" * 64
HEX64_D = "d" * 64

UNIVERSE_SNAPSHOT_ID = "UNI-20240615-test001"
FACTOR_SNAPSHOT_ID = "FAC-20240615-test001"


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _make_universe_member(
    symbol: str = "005930",
    name: str = "Samsung Electronics",
    market: str = "KOSPI",
) -> UniverseMember:
    return UniverseMember(
        symbol=symbol,
        name=name,
        market=market,
        included=True,
        quality_status=UniverseQualityStatus.PASS,
        reason_codes=[],
        exclusion_reasons=[],
        trade_date=AS_OF_DATE,
        close_price=Decimal("70000"),
        trading_value=Decimal("70000000000"),
        risk_tags=[],
        financial_complete=True,
    )


def _make_excluded_universe_member(
    symbol: str = "005930",
    name: str = "Samsung Electronics",
    market: str = "KOSPI",
) -> UniverseMember:
    return UniverseMember(
        symbol=symbol,
        name=name,
        market=market,
        included=False,
        quality_status=UniverseQualityStatus.FAIL,
        reason_codes=[UniverseReasonCode.LISTING_INACTIVE],
        exclusion_reasons=["Listed-stock record is inactive"],
    )


def _make_universe_snapshot(
    members: list[UniverseMember] | None = None,
    *,
    quality_status: UniverseQualityStatus = UniverseQualityStatus.PASS,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    output_fingerprint: str = HEX64_A,
) -> UniverseSnapshot:
    members = members or [_make_universe_member()]
    included = [m for m in members if m.included]
    policy = UniversePolicy()
    manifest = UniverseBuildManifest(
        snapshot_id=UNIVERSE_SNAPSHOT_ID,
        schema_version="p5b.v1",
        as_of_date=AS_OF_DATE,
        created_at=NOW,
        status=quality_status,
        input_fingerprints={"krx-listed": HEX64_B, "krx-daily": HEX64_C},
        output_fingerprint=output_fingerprint,
        total_count=len(members),
        included_count=len(included),
        excluded_count=len(members) - len(included),
        reason_counts={},
        policy=policy.model_dump(mode="json"),
        network_calls=0,
    )
    return UniverseSnapshot(
        snapshot_id=UNIVERSE_SNAPSHOT_ID,
        schema_version="p5b.v1",
        as_of_date=AS_OF_DATE,
        created_at=NOW,
        quality_status=quality_status,
        members=members,
        warnings=warnings or [],
        errors=errors or [],
        output_fingerprint=output_fingerprint,
        manifest=manifest,
    )


def _make_factor_score(
    symbol: str = "005930",
    factor: FactorName = FactorName.VALUE,
    score: Decimal = Decimal("0.8"),
) -> FactorScore:
    reason_map = {
        FactorName.VALUE: FactorReasonCode.VALUE_ATTRACTIVE,
        FactorName.MOMENTUM: FactorReasonCode.MOMENTUM_POSITIVE,
        FactorName.QUALITY: FactorReasonCode.QUALITY_STRONG,
        FactorName.LOW_VOLATILITY: FactorReasonCode.LOW_VOLATILITY_FAVORABLE,
        FactorName.LIQUIDITY: FactorReasonCode.LIQUIDITY_STRONG,
        FactorName.TRADING_VALUE_FLOW: FactorReasonCode.FLOW_POSITIVE,
    }
    return FactorScore(
        symbol=symbol,
        factor=factor,
        score=score,
        quality_status=FactorQualityStatus.PASS,
        reason_codes=[reason_map[factor]],
        evidence={},
    )


def _make_all_factor_scores(symbol: str = "005930") -> list[FactorScore]:
    return [_make_factor_score(symbol, name) for name in FactorName]


def _make_market_regime_snapshot(
    regime: MarketRegime = MarketRegime.RISK_ON,
) -> MarketRegimeSnapshot:
    reason_map = {
        MarketRegime.RISK_ON: FactorReasonCode.MARKET_REGIME_RISK_ON,
        MarketRegime.NEUTRAL: FactorReasonCode.MARKET_REGIME_NEUTRAL,
        MarketRegime.RISK_OFF: FactorReasonCode.MARKET_REGIME_RISK_OFF,
        MarketRegime.CRISIS: FactorReasonCode.MARKET_REGIME_CRISIS,
    }
    return MarketRegimeSnapshot(
        as_of_date=AS_OF_DATE,
        created_at=NOW,
        quality_status=FactorQualityStatus.PASS,
        regime=regime,
        regime_score=Decimal("0.5"),
        reason_codes=[reason_map[regime]],
        evidence={},
    )


def _make_candidate_evidence(
    symbol: str = "005930",
    rank: int = 1,
    *,
    snapshot_id: str = FACTOR_SNAPSHOT_ID,
    regime: MarketRegime = MarketRegime.RISK_ON,
) -> CandidateFactorEvidence:
    factor_scores = {name: Decimal("0.8") for name in FactorName}
    return CandidateFactorEvidence(
        symbol=symbol,
        rank=rank,
        composite_score=Decimal("0.85"),
        factor_scores=factor_scores,
        reason_codes=[
            FactorReasonCode.VALUE_ATTRACTIVE,
            FactorReasonCode.MOMENTUM_POSITIVE,
        ],
        evidence={},
        universe_snapshot_id=UNIVERSE_SNAPSHOT_ID,
        factor_snapshot_id=snapshot_id,
        market_regime=regime,
    )


def _make_factor_snapshot(
    candidates: list[CandidateFactorEvidence] | None = None,
    *,
    quality_status: FactorQualityStatus = FactorQualityStatus.PASS,
    regime: MarketRegime = MarketRegime.RISK_ON,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    output_fingerprint: str = HEX64_D,
) -> FactorSnapshot:
    candidates = candidates or [_make_candidate_evidence()]
    scores: list[FactorScore] = []
    for candidate in candidates:
        scores.extend(_make_all_factor_scores(candidate.symbol))

    market_regime = _make_market_regime_snapshot(regime)
    policy = FactorPolicy()

    manifest = FactorBuildManifest(
        snapshot_id=FACTOR_SNAPSHOT_ID,
        schema_version="p5c.v1",
        as_of_date=AS_OF_DATE,
        created_at=NOW,
        status=quality_status,
        universe_snapshot_id=UNIVERSE_SNAPSHOT_ID,
        universe_output_fingerprint=HEX64_A,
        input_fingerprints={"universe": HEX64_A, "daily_prices": HEX64_B},
        output_fingerprint=output_fingerprint,
        symbol_count=len(candidates),
        factor_score_count=len(scores),
        candidate_count=len(candidates),
        market_regime=regime,
        reason_counts={},
        policy=policy.model_dump(mode="json"),
        network_calls=0,
    )
    return FactorSnapshot(
        snapshot_id=FACTOR_SNAPSHOT_ID,
        schema_version="p5c.v1",
        as_of_date=AS_OF_DATE,
        created_at=NOW,
        universe_snapshot_id=UNIVERSE_SNAPSHOT_ID,
        universe_output_fingerprint=HEX64_A,
        quality_status=quality_status,
        scores=scores,
        market_regime=market_regime,
        candidates=candidates,
        warnings=warnings or [],
        errors=errors or [],
        output_fingerprint=output_fingerprint,
        manifest=manifest,
    )


# ---------------------------------------------------------------------------
# Tests: Valid evidence assembly
# ---------------------------------------------------------------------------

class TestCandidateEvidenceBuilderValid:
    """Tests for valid candidate evidence assembly."""

    def test_builds_valid_evidence_packet(self):
        """Builder produces a valid CandidateEvidencePacket with PASS status."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.status == CandidateEvidenceStatus.PASS
        assert len(packet.items) > 0
        assert len(packet.qwen_inputs) == len(packet.items)

    def test_evidence_includes_lineage_fingerprint(self):
        """Evidence packet includes LineageFingerprint from upstream stages."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage is not None
        assert isinstance(packet.lineage, LineageFingerprint)

    def test_lineage_includes_universe_snapshot_id(self):
        """Lineage carries the universe snapshot ID."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage.universe_snapshot_id == universe.snapshot_id

    def test_lineage_includes_universe_output_fingerprint(self):
        """Lineage carries the universe output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage.universe_output_fingerprint == universe.output_fingerprint

    def test_lineage_includes_factor_snapshot_id(self):
        """Lineage carries the factor snapshot ID."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage.factor_snapshot_id == factor.snapshot_id

    def test_lineage_includes_factor_output_fingerprint(self):
        """Lineage carries the factor output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage.factor_output_fingerprint == factor.output_fingerprint

    def test_packet_output_fingerprint_is_set(self):
        """Packet lineage includes the packet output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.lineage.packet_output_fingerprint is not None
        assert packet.lineage.packet_output_fingerprint == packet.output_fingerprint

    def test_lineage_propagated_to_items(self):
        """Lineage fingerprint is propagated to each evidence item."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert item.lineage == packet.lineage

    def test_lineage_propagated_to_qwen_inputs(self):
        """Lineage fingerprint is propagated to each Qwen decision input."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for qwen_input in packet.qwen_inputs:
            assert qwen_input.lineage == packet.lineage

    def test_evidence_includes_all_factor_scores(self):
        """Each evidence item includes all factor score dimensions."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert len(item.factor_scores) == len(FactorName)
            for name in FactorName:
                assert name in item.factor_scores

    def test_evidence_includes_regime_context(self):
        """Each evidence item includes market regime context."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert item.regime_context is not None
            assert item.regime_context.regime == factor.market_regime.regime

    def test_evidence_includes_universe_metadata(self):
        """Evidence items include universe member metadata."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert "universe_member" in item.evidence
            member_info = item.evidence["universe_member"]
            assert "market" in member_info
            assert "close_price" in member_info
            assert "trading_value" in member_info

    def test_no_network_calls(self):
        """Evidence packet records zero network calls."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.network_calls == 0

    def test_output_fingerprint_is_sha256(self):
        """Output fingerprint is a 64-character hex string."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(packet.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in packet.output_fingerprint)

    def test_strategy_id_propagated(self):
        """Strategy ID is propagated to items and manifest."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.strategy_id == "MOMENTUM"
        for item in packet.items:
            assert item.strategy_id == "MOMENTUM"

    def test_multiple_candidates(self):
        """Builder handles multiple candidates correctly."""
        members = [
            _make_universe_member("005930", "Samsung Electronics"),
            _make_universe_member("000660", "SK Hynix"),
        ]
        candidates = [
            _make_candidate_evidence("005930", rank=1),
            _make_candidate_evidence("000660", rank=2),
        ]
        universe = _make_universe_snapshot(members=members)
        factor = _make_factor_snapshot(candidates=candidates)
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(packet.items) == 2
        assert packet.items[0].rank == 1
        assert packet.items[1].rank == 2

    def test_max_candidates_limits_selection(self):
        """max_candidates limits the number of selected candidates."""
        members = [
            _make_universe_member("005930", "Samsung Electronics"),
            _make_universe_member("000660", "SK Hynix"),
        ]
        candidates = [
            _make_candidate_evidence("005930", rank=1),
            _make_candidate_evidence("000660", rank=2),
        ]
        universe = _make_universe_snapshot(members=members)
        factor = _make_factor_snapshot(candidates=candidates)
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM", max_candidates=1)

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(packet.items) == 1
        assert packet.items[0].symbol == "005930"


# ---------------------------------------------------------------------------
# Tests: Fail-closed behavior
# ---------------------------------------------------------------------------

class TestCandidateEvidenceBuilderFailClosed:
    """Tests for fail-closed behavior on invalid inputs."""

    def test_fail_closed_on_universe_not_pass(self):
        """Builder fails closed when universe quality status is not PASS."""
        universe = _make_universe_snapshot(
            members=[_make_excluded_universe_member()],
            quality_status=UniverseQualityStatus.FAIL,
        )
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value in str(exc_info.value)

    def test_fail_closed_on_factor_not_pass(self):
        """Builder fails closed when factor quality status is not PASS."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot(
            quality_status=FactorQualityStatus.FAIL,
        )
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.FACTOR_NOT_PASS.value in str(exc_info.value)

    def test_fail_closed_on_crisis_regime(self):
        """Builder fails closed when market regime is CRISIS."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot(regime=MarketRegime.CRISIS)
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.MARKET_REGIME_CRISIS.value in str(exc_info.value)

    def test_fail_closed_on_no_candidates(self):
        """Builder fails closed when factor snapshot has no candidates."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot(
            candidates=[],
            quality_status=FactorQualityStatus.WARN,
        )
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError):
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

    def test_fail_closed_on_universe_warnings(self):
        """Builder fails closed when universe has warnings."""
        universe = _make_universe_snapshot(warnings=["test warning"])
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value in str(exc_info.value)

    def test_fail_closed_on_factor_warnings(self):
        """Builder fails closed when factor snapshot has warnings."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot(warnings=["test warning"])
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.FACTOR_NOT_PASS.value in str(exc_info.value)

    def test_fail_closed_on_universe_errors(self):
        """Builder fails closed when universe has errors."""
        universe = _make_universe_snapshot(errors=["test error"])
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError):
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

    def test_fail_closed_on_factor_errors(self):
        """Builder fails closed when factor snapshot has errors."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot(
            quality_status=FactorQualityStatus.WARN,
            errors=["test error"],
        )
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError):
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

    def test_fail_closed_on_missing_universe_member(self):
        """Builder fails closed when a candidate symbol is not in the universe."""
        universe = _make_universe_snapshot(
            members=[_make_universe_member("005930")]
        )
        factor = _make_factor_snapshot(
            candidates=[_make_candidate_evidence("999999")]
        )
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        with pytest.raises(CandidateEvidenceBuildError) as exc_info:
            builder.build(
                universe=universe,
                factor_snapshot=factor,
                as_of_date=AS_OF_DATE,
                now=NOW,
            )

        assert CandidateEvidenceBlockCode.UNIVERSE_NOT_PASS.value in str(exc_info.value)

    def test_fail_closed_on_empty_strategy_id(self):
        """Builder fails closed when strategy_id is empty."""
        with pytest.raises(ValueError, match="strategy_id is required"):
            CandidateEvidenceBuilder(strategy_id="")

    def test_fail_closed_on_invalid_max_candidates(self):
        """Builder fails closed when max_candidates is less than 1."""
        with pytest.raises(ValueError, match="max_candidates"):
            CandidateEvidenceBuilder(strategy_id="MOMENTUM", max_candidates=0)


# ---------------------------------------------------------------------------
# Tests: Compatibility with Target Weight builder
# ---------------------------------------------------------------------------

class TestTargetWeightCompatibility:
    """Tests for compatibility with Target Weight builder (P5E)."""

    def test_evidence_compatible_with_target_weight_builder(self):
        """Candidate evidence packet is consumable by TargetWeightBuilder."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert target_snapshot.status == PortfolioTargetStatus.PASS
        assert len(target_snapshot.proposals) > 0

    def test_target_snapshot_lineage_carries_candidate_fingerprint(self):
        """Target snapshot lineage carries the candidate output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert target_snapshot.lineage.candidate_output_fingerprint == packet.output_fingerprint
        assert target_snapshot.lineage.candidate_packet_id == packet.packet_id

    def test_target_snapshot_lineage_carries_universe_fingerprint(self):
        """Target snapshot lineage carries the universe fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert target_snapshot.lineage.universe_snapshot_id == universe.snapshot_id
        assert target_snapshot.lineage.universe_output_fingerprint == universe.output_fingerprint

    def test_target_snapshot_lineage_carries_factor_fingerprint(self):
        """Target snapshot lineage carries the factor fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert target_snapshot.lineage.factor_snapshot_id == factor.snapshot_id
        assert target_snapshot.lineage.factor_output_fingerprint == factor.output_fingerprint

    def test_target_snapshot_has_proposals(self):
        """Target snapshot produced from evidence has at least one proposal."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(target_snapshot.proposals) > 0
        assert target_snapshot.proposals[0].symbol == "005930"

    def test_target_snapshot_has_decision_evidence(self):
        """Target snapshot has decision evidence for each proposal."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        policy = StrategyPolicy(strategy_id="MOMENTUM")
        target_builder = TargetWeightBuilder(policy=policy)
        target_snapshot = target_builder.build(
            packet=packet,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(target_snapshot.decision_evidence) == len(target_snapshot.proposals)


# ---------------------------------------------------------------------------
# Tests: Safety (secrets and raw data rejection)
# ---------------------------------------------------------------------------

class TestCandidateEvidenceSafety:
    """Tests for safety: secrets and raw data rejection."""

    def test_assert_safe_evidence_rejects_secret_key(self):
        """assert_safe_evidence rejects sensitive keys like 'password'."""
        with pytest.raises(ValueError, match="Sensitive field"):
            assert_safe_evidence({"password": "secret123"})

    def test_assert_safe_evidence_rejects_api_key(self):
        """assert_safe_evidence rejects 'api_key' fields."""
        with pytest.raises(ValueError, match="Sensitive field"):
            assert_safe_evidence({"api_key": "test-key"})

    def test_assert_safe_evidence_rejects_token(self):
        """assert_safe_evidence rejects 'token' fields."""
        with pytest.raises(ValueError, match="Sensitive field"):
            assert_safe_evidence({"token": "abc123"})

    def test_assert_safe_evidence_rejects_raw_key(self):
        """assert_safe_evidence rejects raw data keys."""
        with pytest.raises(ValueError, match="Raw data field"):
            assert_safe_evidence({"raw": "some data"})

    def test_assert_safe_evidence_rejects_raw_response_key(self):
        """assert_safe_evidence rejects 'raw_response' keys."""
        with pytest.raises(ValueError, match="Raw data field"):
            assert_safe_evidence({"raw_response": "data"})

    def test_assert_safe_evidence_rejects_raw_qwen_key(self):
        """assert_safe_evidence rejects 'raw_qwen' keys."""
        with pytest.raises(ValueError, match="Raw data field"):
            assert_safe_evidence({"raw_qwen": "data"})

    def test_assert_safe_evidence_rejects_nested_secret(self):
        """assert_safe_evidence rejects secrets nested in dicts."""
        with pytest.raises(ValueError, match="Sensitive field"):
            assert_safe_evidence({"level1": {"token": "abc"}})

    def test_assert_safe_evidence_rejects_secret_in_list(self):
        """assert_safe_evidence rejects secrets nested in lists."""
        with pytest.raises(ValueError, match="Sensitive field"):
            assert_safe_evidence([{"secret": "abc"}])

    def test_assert_safe_evidence_accepts_clean_data(self):
        """assert_safe_evidence accepts data without secrets or raw keys."""
        clean_data = {"symbol": "005930", "score": 0.85, "reason": "VALUE_ATTRACTIVE"}
        assert_safe_evidence(clean_data)

    def test_packet_has_no_secrets(self):
        """Built packet does not contain secrets or raw data."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        dump = packet.model_dump(mode="json")
        assert_safe_evidence(dump)


# ---------------------------------------------------------------------------
# Tests: Qwen decision input structure
# ---------------------------------------------------------------------------

class TestQwenDecisionInput:
    """Tests for Qwen decision input structure in the evidence packet."""

    def test_qwen_input_has_correct_purpose(self):
        """Qwen decision input has the correct purpose field."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for qwen_input in packet.qwen_inputs:
            assert qwen_input.purpose == "QWEN_DECISION_EVIDENCE"

    def test_qwen_input_has_output_contract(self):
        """Qwen decision input includes an output contract."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for qwen_input in packet.qwen_inputs:
            assert "schema_id" in qwen_input.output_contract
            assert qwen_input.output_contract["schema_id"] == "docs/schemas/ai_decision.schema.json"

    def test_qwen_input_has_instructions(self):
        """Qwen decision input includes safety instructions."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for qwen_input in packet.qwen_inputs:
            assert len(qwen_input.instructions) > 0
            instructions_text = " ".join(qwen_input.instructions).lower()
            assert "broker" in instructions_text or "network" in instructions_text or "order" in instructions_text

    def test_qwen_input_count_matches_items(self):
        """Qwen input count matches item count."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert len(packet.qwen_inputs) == len(packet.items)

    def test_qwen_input_references_correct_candidate(self):
        """Each Qwen input references the correct candidate item."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for i, qwen_input in enumerate(packet.qwen_inputs):
            assert qwen_input.candidate.symbol == packet.items[i].symbol
            assert qwen_input.candidate.rank == packet.items[i].rank

    def test_qwen_input_has_lineage(self):
        """Each Qwen input has a lineage fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for qwen_input in packet.qwen_inputs:
            assert qwen_input.lineage is not None
            assert qwen_input.lineage.universe_snapshot_id == universe.snapshot_id
            assert qwen_input.lineage.factor_snapshot_id == factor.snapshot_id


# ---------------------------------------------------------------------------
# Tests: Manifest consistency
# ---------------------------------------------------------------------------

class TestCandidateEvidenceManifest:
    """Tests for manifest consistency in the evidence packet."""

    def test_manifest_item_count_matches_items(self):
        """Manifest item count matches the actual number of items."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.item_count == len(packet.items)

    def test_manifest_qwen_input_count_matches(self):
        """Manifest Qwen input count matches the actual number of Qwen inputs."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.qwen_input_count == len(packet.qwen_inputs)

    def test_manifest_output_fingerprint_matches_packet(self):
        """Manifest output fingerprint matches the packet output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.output_fingerprint == packet.output_fingerprint

    def test_manifest_status_matches_packet(self):
        """Manifest status matches the packet status."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.status == packet.status

    def test_manifest_has_reason_counts(self):
        """Manifest includes reason code counts."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert isinstance(packet.manifest.reason_counts, dict)
        assert len(packet.manifest.reason_counts) > 0

    def test_manifest_has_market_regime(self):
        """Manifest includes the market regime."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.market_regime == factor.market_regime.regime

    def test_manifest_network_calls_zero(self):
        """Manifest records zero network calls."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.network_calls == 0

    def test_manifest_lineage_matches_packet_lineage(self):
        """Manifest lineage matches the packet lineage."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet.manifest.lineage == packet.lineage


# ---------------------------------------------------------------------------
# Tests: Evidence item structure
# ---------------------------------------------------------------------------

class TestCandidateEvidenceItem:
    """Tests for evidence item structure."""

    def test_item_has_symbol(self):
        """Each evidence item has a valid 6-digit symbol."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert len(item.symbol) == 6
            assert item.symbol.isdigit()

    def test_item_has_name(self):
        """Each evidence item has a non-empty name."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert item.name is not None
            assert len(item.name) > 0

    def test_item_has_rank(self):
        """Each evidence item has a rank >= 1."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert item.rank >= 1

    def test_item_has_composite_score(self):
        """Each evidence item has a composite score between 0 and 1."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert Decimal("0") <= item.composite_score <= Decimal("1")

    def test_item_has_reason_codes(self):
        """Each evidence item has at least one reason code."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert len(item.reason_codes) > 0

    def test_item_has_risk_notes(self):
        """Each evidence item has at least one risk note."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert len(item.risk_notes) > 0

    def test_item_has_invalidate_if(self):
        """Each evidence item has invalidate_if conditions."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert len(item.invalidate_if) > 0

    def test_item_reason_codes_are_unique(self):
        """Reason codes are unique and sorted."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert item.reason_codes == sorted(set(item.reason_codes))

    def test_item_evidence_includes_composite_score(self):
        """Item evidence includes the composite score."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert "composite_score" in item.evidence

    def test_item_evidence_includes_source_factor_reason_codes(self):
        """Item evidence includes source factor reason codes."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        for item in packet.items:
            assert "source_factor_reason_codes" in item.evidence
            assert len(item.evidence["source_factor_reason_codes"]) > 0


# ---------------------------------------------------------------------------
# Tests: Determinism
# ---------------------------------------------------------------------------

class TestCandidateEvidenceDeterminism:
    """Tests for deterministic output."""

    def test_same_inputs_produce_same_output_fingerprint(self):
        """Same inputs produce the same output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet1 = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        packet2 = builder.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet1.output_fingerprint == packet2.output_fingerprint

    def test_different_strategy_id_produces_different_fingerprint(self):
        """Different strategy_id produces a different output fingerprint."""
        universe = _make_universe_snapshot()
        factor = _make_factor_snapshot()

        builder1 = CandidateEvidenceBuilder(strategy_id="MOMENTUM")
        builder2 = CandidateEvidenceBuilder(strategy_id="VALUE")

        packet1 = builder1.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        packet2 = builder2.build(
            universe=universe,
            factor_snapshot=factor,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet1.output_fingerprint != packet2.output_fingerprint

    def test_different_universe_produces_different_fingerprint(self):
        """Different universe output fingerprint produces a different packet fingerprint."""
        universe1 = _make_universe_snapshot(output_fingerprint=HEX64_A)
        universe2 = _make_universe_snapshot(output_fingerprint=("e" * 64))
        
        factor1 = _make_factor_snapshot(output_fingerprint=HEX64_D)
        
        # factor2 has universe_output_fingerprint matching universe2
        factor2_data = _make_factor_snapshot(output_fingerprint=HEX64_D)
        manifest2 = factor2_data.manifest.model_copy(update={"universe_output_fingerprint": ("e" * 64)})
        factor2 = factor2_data.model_copy(update={
            "universe_output_fingerprint": ("e" * 64),
            "manifest": manifest2
        })
        
        builder = CandidateEvidenceBuilder(strategy_id="MOMENTUM")

        packet1 = builder.build(
            universe=universe1,
            factor_snapshot=factor1,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )
        packet2 = builder.build(
            universe=universe2,
            factor_snapshot=factor2,
            as_of_date=AS_OF_DATE,
            now=NOW,
        )

        assert packet1.output_fingerprint != packet2.output_fingerprint
