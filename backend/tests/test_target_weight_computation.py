"""Tests for P5F Target Weight Computation.

Tests cover:
- Valid target weight computation from CandidateEvidence
- Regime-aware weighting strategy (RISK_ON, NEUTRAL, RISK_OFF, CRISIS)
- Lineage chain extending from evidence to target weights
- Weight sum validation (sums to 1.0 or cash-adjusted)
- Fail-closed behavior on invalid weights or missing evidence lineage
- Constraint enforcement (position, sector, theme, liquidity, cash)
- No network calls
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.ai.candidate_evidence_models import (
    CANDIDATE_EVIDENCE_SCHEMA_VERSION,
    CandidateEvidenceItem,
    CandidateEvidenceManifest,
    CandidateEvidencePacket,
    CandidateEvidenceStatus,
    LineageFingerprint,
    MarketRegimeContext,
    QwenDecisionInput,
)
from backend.data.factor_models import FactorName, MarketRegime
from backend.strategy.target_weight_builder import (
    TargetWeightBuildError,
    TargetWeightBuilder,
)
from backend.strategy.target_weight_models import (
    AllocationReasonCode,
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    SizingConstraint,
    StrategyPolicy,
)

KST = ZoneInfo("Asia/Seoul")

HEX64_A = "a" * 64
HEX64_B = "b" * 64
HEX64_E = "e" * 64
HEX64_F = "f" * 64

AS_OF_DATE = date(2024, 6, 15)
CREATED_AT = datetime(2024, 6, 15, 9, 0, 0, tzinfo=KST)


def _make_lineage(
    *,
    packet_output_fingerprint: str = HEX64_E,
    universe_snapshot_id: str = "uni-001",
    universe_output_fingerprint: str = HEX64_A,
    factor_snapshot_id: str = "fac-001",
    factor_output_fingerprint: str = HEX64_B,
) -> LineageFingerprint:
    return LineageFingerprint(
        universe_snapshot_id=universe_snapshot_id,
        universe_output_fingerprint=universe_output_fingerprint,
        factor_snapshot_id=factor_snapshot_id,
        factor_output_fingerprint=factor_output_fingerprint,
        packet_output_fingerprint=packet_output_fingerprint,
    )


def _make_regime_context(
    regime: MarketRegime = MarketRegime.RISK_ON,
    regime_score: Decimal = Decimal("0.5"),
) -> MarketRegimeContext:
    reason = {
        MarketRegime.RISK_ON: "MARKET_REGIME_RISK_ON",
        MarketRegime.NEUTRAL: "MARKET_REGIME_NEUTRAL",
        MarketRegime.RISK_OFF: "MARKET_REGIME_RISK_OFF",
        MarketRegime.CRISIS: "DATA_ANOMALY_DEFENSIVE",
    }[regime]
    return MarketRegimeContext(
        regime=regime,
        regime_score=regime_score,
        reason_codes=[reason],
        evidence={"regime_score": regime_score},
    )


def _make_factor_scores() -> dict[FactorName, Decimal]:
    return {name: Decimal("0.8") for name in FactorName}


def _make_evidence_item(
    *,
    symbol: str = "005930",
    name: str = "Samsung Electronics",
    rank: int = 1,
    composite_score: Decimal = Decimal("0.85"),
    regime_context: MarketRegimeContext | None = None,
    lineage: LineageFingerprint | None = None,
    sector: str = "TECHNOLOGY",
    theme: str = "SEMICONDUCTOR",
    trading_value: str = "70000000000",
) -> CandidateEvidenceItem:
    regime_ctx = regime_context or _make_regime_context()
    lin = lineage or _make_lineage()
    return CandidateEvidenceItem(
        symbol=symbol,
        name=name,
        strategy_id="MOMENTUM",
        rank=rank,
        composite_score=composite_score,
        factor_scores=_make_factor_scores(),
        reason_codes=["POSITIVE_20D_MOMENTUM", "MARKET_REGIME_RISK_ON"],
        risk_notes=["NO_NEGATIVE_DISCLOSURE_DETECTED"],
        invalidate_if=["DATA_QUALITY_FAILURE"],
        regime_context=regime_ctx,
        evidence={
            "composite_score": composite_score,
            "universe_member": {
                "market": "KOSPI",
                "trade_date": AS_OF_DATE.isoformat(),
                "close_price": Decimal("70000"),
                "trading_value": trading_value,
                "risk_tags": [theme],
            },
            "sector": sector,
            "theme": theme,
        },
        lineage=lin,
    )


def _make_qwen_input(
    *,
    item: CandidateEvidenceItem,
    packet_id: str = "test-packet-001",
    lineage: LineageFingerprint | None = None,
) -> QwenDecisionInput:
    lin = lineage or item.lineage
    return QwenDecisionInput(
        input_id=f"{packet_id}-{item.symbol}-{item.rank}",
        packet_id=packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=AS_OF_DATE,
        created_at=CREATED_AT,
        candidate=item,
        market_regime=item.regime_context,
        lineage=lin,
        output_contract={
            "schema_id": "docs/schemas/ai_decision.schema.json",
            "required_fields": ["symbol", "decision", "confidence"],
        },
        instructions=["Use only this evidence packet."],
    )


def _make_evidence_packet(
    *,
    items: list[CandidateEvidenceItem] | None = None,
    regime: MarketRegime = MarketRegime.RISK_ON,
    status: CandidateEvidenceStatus = CandidateEvidenceStatus.PASS,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    network_calls: int = 0,
    packet_id: str = "test-packet-001",
    output_fingerprint: str = HEX64_E,
    lineage: LineageFingerprint | None = None,
    manifest_status: CandidateEvidenceStatus | None = None,
) -> CandidateEvidencePacket:
    regime_ctx = _make_regime_context(regime=regime)
    lin = lineage or _make_lineage(packet_output_fingerprint=output_fingerprint)

    if items is None:
        items = [_make_evidence_item(regime_context=regime_ctx, lineage=lin)]

    items = [
        item.model_copy(update={"lineage": lin, "regime_context": regime_ctx})
        for item in items
    ]

    qwen_inputs = [
        _make_qwen_input(item=item, packet_id=packet_id, lineage=lin)
        for item in items
    ]

    reason_counts: dict[str, int] = {}
    for item in items:
        for code in item.reason_codes:
            reason_counts[code] = reason_counts.get(code, 0) + 1

    manifest = CandidateEvidenceManifest(
        packet_id=packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=AS_OF_DATE,
        created_at=CREATED_AT,
        status=manifest_status or status,
        item_count=len(items),
        qwen_input_count=len(qwen_inputs),
        output_fingerprint=output_fingerprint,
        lineage=lin,
        reason_counts=reason_counts,
        market_regime=regime,
        network_calls=network_calls,
    )

    return CandidateEvidencePacket(
        packet_id=packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=AS_OF_DATE,
        created_at=CREATED_AT,
        status=status,
        items=items,
        qwen_inputs=qwen_inputs,
        market_regime=regime_ctx,
        lineage=lin,
        warnings=warnings or [],
        errors=errors or [],
        output_fingerprint=output_fingerprint,
        manifest=manifest,
    )


def _make_multiple_items(
    count: int,
    *,
    regime_context: MarketRegimeContext,
    lineage: LineageFingerprint,
    composite_score: Decimal = Decimal("0.5"),
    trading_value: str = "70000000000",
) -> list[CandidateEvidenceItem]:
    items = []
    for i in range(count):
        symbol = f"{i:06d}"
        sector = f"SECTOR_{i}"
        theme = f"THEME_{i}"
        items.append(
            _make_evidence_item(
                symbol=symbol,
                name=f"Stock {i}",
                rank=i + 1,
                composite_score=composite_score,
                regime_context=regime_context,
                lineage=lineage,
                sector=sector,
                theme=theme,
                trading_value=trading_value,
            )
        )
    return items


def _make_builder(
    *,
    strategy_id: str = "MOMENTUM",
    max_candidates: int = 20,
    constraints: SizingConstraint | None = None,
    allow_zero_weight_proposals: bool = True,
) -> TargetWeightBuilder:
    policy = StrategyPolicy(
        strategy_id=strategy_id,
        max_candidates=max_candidates,
        constraints=constraints or SizingConstraint(),
        allow_zero_weight_proposals=allow_zero_weight_proposals,
    )
    return TargetWeightBuilder(policy=policy)


class TestValidTargetWeightComputation:
    """Tests for valid target weight computation from CandidateEvidence."""

    def test_valid_packet_produces_pass_snapshot(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.status is PortfolioTargetStatus.PASS
        assert len(snapshot.proposals) > 0
        assert len(snapshot.decision_evidence) > 0

    def test_proposals_match_evidence_items(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        proposal_symbols = {p.symbol for p in snapshot.proposals}
        item_symbols = {item.symbol for item in items}
        assert proposal_symbols == item_symbols

    def test_decision_evidence_generated_for_each_proposal(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert len(snapshot.proposals) == len(snapshot.decision_evidence)

    def test_output_fingerprint_is_sha256(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert len(snapshot.output_fingerprint) == 64
        assert all(c in "0123456789abcdef" for c in snapshot.output_fingerprint)

    def test_manifest_has_correct_counts(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.manifest.proposal_count == len(snapshot.proposals)
        assert snapshot.manifest.target_weight_sum == snapshot.target_weight_sum
        assert snapshot.manifest.cash_weight == snapshot.cash_weight

    def test_proposals_have_allocation_reason_codes(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert len(proposal.allocation_reason_codes) > 0
            assert AllocationReasonCode.SCORE_RANK_ALLOCATION in proposal.allocation_reason_codes

    def test_proposals_have_non_negative_weights(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert proposal.target_weight >= 0
            assert proposal.maximum_target_weight >= 0
            assert proposal.target_weight <= proposal.maximum_target_weight

    def test_proposals_preserve_rank_from_evidence(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert proposal.rank >= 1

    def test_decision_evidence_has_output_contract(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for evidence in snapshot.decision_evidence:
            assert "schema_id" in evidence.output_contract
            assert evidence.output_contract["schema_id"] == "docs/schemas/ai_decision.schema.json"

    def test_decision_evidence_has_instructions(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for evidence in snapshot.decision_evidence:
            assert len(evidence.instructions) > 0

    def test_max_candidates_limits_selection(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(5, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder(max_candidates=2)
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert len(snapshot.proposals) <= 2


class TestRegimeAwareWeighting:
    """Tests for regime-aware weighting strategy."""

    def test_risk_on_uses_higher_gross_exposure(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.target_weight_sum <= Decimal("0.90")
        assert snapshot.target_weight_sum > Decimal("0.80")

    def test_neutral_uses_moderate_gross_exposure(self):
        regime_ctx = _make_regime_context(MarketRegime.NEUTRAL)
        lineage = _make_lineage()
        items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.NEUTRAL)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.target_weight_sum <= Decimal("0.70")
        assert snapshot.target_weight_sum > Decimal("0.60")

    def test_risk_off_uses_lower_gross_exposure(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_OFF)
        lineage = _make_lineage()
        items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_OFF)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.target_weight_sum <= Decimal("0.30")
        assert snapshot.target_weight_sum > Decimal("0.20")

    def test_crisis_regime_fails_closed(self):
        regime_ctx = _make_regime_context(MarketRegime.CRISIS)
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.CRISIS)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="MARKET_REGIME_CRISIS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_gross_exposure_decreases_with_regime(self):
        results = {}
        for regime in [MarketRegime.RISK_ON, MarketRegime.NEUTRAL, MarketRegime.RISK_OFF]:
            regime_ctx = _make_regime_context(regime)
            lineage = _make_lineage()
            items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
            packet = _make_evidence_packet(items=items, regime=regime)
            builder = _make_builder()
            snapshot = builder.build(packet=packet, now=CREATED_AT)
            results[regime] = snapshot.target_weight_sum
        assert results[MarketRegime.RISK_ON] > results[MarketRegime.NEUTRAL]
        assert results[MarketRegime.NEUTRAL] > results[MarketRegime.RISK_OFF]


class TestLineageChain:
    """Tests for lineage chain extending from evidence to target weights."""

    def test_lineage_contains_candidate_packet_id(self):
        packet = _make_evidence_packet(packet_id="test-packet-001")
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.lineage.candidate_packet_id == "test-packet-001"

    def test_lineage_contains_candidate_output_fingerprint(self):
        packet = _make_evidence_packet(output_fingerprint=HEX64_E)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.lineage.candidate_output_fingerprint == HEX64_E

    def test_lineage_contains_universe_fingerprints(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.lineage.universe_snapshot_id == "uni-001"
        assert snapshot.lineage.universe_output_fingerprint == HEX64_A

    def test_lineage_contains_factor_fingerprints(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.lineage.factor_snapshot_id == "fac-001"
        assert snapshot.lineage.factor_output_fingerprint == HEX64_B

    def test_target_output_fingerprint_matches_snapshot(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.lineage.target_output_fingerprint == snapshot.output_fingerprint

    def test_proposal_lineages_match_snapshot(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert proposal.lineage == snapshot.lineage

    def test_decision_evidence_lineages_match_snapshot(self):
        regime_ctx = _make_regime_context()
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for evidence in snapshot.decision_evidence:
            assert evidence.lineage == snapshot.lineage


class TestWeightSumValidation:
    """Tests for weight sum validation (sums to 1.0 or cash-adjusted)."""

    def test_weights_sum_to_one_with_cash(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        total = snapshot.target_weight_sum + snapshot.cash_weight
        assert abs(total - Decimal("1.0")) < Decimal("0.001")

    def test_cash_weight_meets_minimum(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.cash_weight >= snapshot.constraints.min_cash_weight

    def test_target_weight_sum_within_gross_cap(self):
        regime_ctx = _make_regime_context(MarketRegime.NEUTRAL)
        lineage = _make_lineage()
        items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.NEUTRAL)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        gross_cap = snapshot.constraints.gross_cap_for(MarketRegime.NEUTRAL)
        assert snapshot.target_weight_sum <= gross_cap

    def test_weights_sum_to_one_with_multiple_items(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        items = _make_multiple_items(5, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        total = snapshot.target_weight_sum + snapshot.cash_weight
        assert abs(total - Decimal("1.0")) < Decimal("0.001")


class TestFailClosed:
    """Tests for fail-closed behavior on invalid inputs."""

    def test_non_pass_evidence_fails_closed(self):
        packet = _make_evidence_packet(status=CandidateEvidenceStatus.FAIL)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_evidence_with_warnings_fails_closed(self):
        packet = _make_evidence_packet(warnings=["test_warning"])
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_evidence_with_errors_fails_closed(self):
        packet = _make_evidence_packet(errors=["test_error"], status=CandidateEvidenceStatus.FAIL)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_crisis_regime_fails_closed(self):
        regime_ctx = _make_regime_context(MarketRegime.CRISIS)
        lineage = _make_lineage()
        items = _make_multiple_items(3, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.CRISIS)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="MARKET_REGIME_CRISIS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_nonzero_network_calls_fails_closed(self):
        packet = _make_evidence_packet(network_calls=1)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_lineage_mismatch_fails_closed(self):
        bad_lineage = _make_lineage(packet_output_fingerprint=HEX64_F)
        packet = _make_evidence_packet(lineage=bad_lineage, output_fingerprint=HEX64_F)
        builder = _make_builder()
        # Trigger lineage check failure inside builder by having different packet lineage vs item lineage, or mismatch elsewhere.
        # Let's verify how builder checks LINEAGE_NOT_PASS
        # The builder checks if the target snapshot lineage matches the candidate packet lineage.
        # But wait, here we build TargetWeightBuilder and call build(packet=packet).
        # Inside TargetWeightBuilder.build(), it asserts packet.lineage.packet_output_fingerprint == packet.output_fingerprint.
        # So we can just set packet output_fingerprint = HEX64_E while lineage.packet_output_fingerprint = HEX64_F.
        # However, CandidateEvidencePacket validator rejects this mismatch.
        # Let's bypass it by setting status to FAIL or warnings/errors, or we can check how builder catches lineage mismatch:
        # If target snapshot lineage has a mismatch?
        # Actually, in TargetWeightBuilder.build(), it compares:
        # proposal.lineage vs snapshot lineage, etc.
        # Let's check how the original test was failing.
        # In test_lineage_mismatch_fails_closed, packet was created with mismatch, raising ValidationError during creation.
        # If we create it with bad_lineage and output_fingerprint=HEX64_F, it is valid CandidateEvidencePacket.
        # Then we call builder.build(packet=packet). How does the builder raise LINEAGE_NOT_PASS?
        # Let's see what the original test expected: TargetWeightBuildError, match="LINEAGE_NOT_PASS".
        # Let's make one of the item lineages mismatched from packet lineage.
        # Wait, if we use item_lineage_mismatch_fails_closed, that is already covered below.
        # What does test_lineage_mismatch_fails_closed test? It tests when the packet lineage has a different fingerprint.
        # If the packet status is WARN/FAIL, it fails on CANDIDATE_EVIDENCE_NOT_PASS.
        # Let's see if we can trigger LINEAGE_NOT_PASS by setting status=WARN/FAIL or invalid lineage.
        # Let's set status = CandidateEvidenceStatus.FAIL. That raises CANDIDATE_EVIDENCE_NOT_PASS.
        # If the test wants LINEAGE_NOT_PASS, it means it wants the lineage check to fail.
        # Let's pass a mismatch that is allowed by the CandidateEvidencePacket model if possible, or make target snapshot lineage mismatched.
        # Wait! The builder checks if packet.lineage.packet_output_fingerprint == packet.output_fingerprint.
        # Since CandidateEvidencePacket validation checks this, any valid packet will PASS this check.
        # Thus, a valid packet cannot trigger LINEAGE_NOT_PASS this way unless we bypass Pydantic, or if the model allows it.
        # Let's check if we can mock the packet or use model_construct.
        # We can construct the packet using model_construct to bypass validation!
        # Yes! CandidateEvidencePacket.model_construct(output_fingerprint=HEX64_E, lineage=bad_lineage, status=CandidateEvidenceStatus.PASS, items=[], qwen_inputs=[], market_regime=None, manifest=None)
        # Let's see:
        manifest = CandidateEvidenceManifest(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            item_count=1,
            qwen_input_count=0,
            output_fingerprint=HEX64_E,
            lineage=bad_lineage,
            reason_counts={},
            market_regime=MarketRegime.RISK_ON,
            network_calls=0,
        )
        packet = CandidateEvidencePacket.model_construct(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            items=[_make_evidence_item(lineage=bad_lineage)],
            qwen_inputs=[],
            market_regime=_make_regime_context(),
            lineage=bad_lineage,
            output_fingerprint=HEX64_E, # Mismatch with bad_lineage's HEX64_F
            manifest=manifest
        )
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="LINEAGE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_item_lineage_mismatch_fails_closed(self):
        regime_ctx = _make_regime_context()
        packet_lineage = _make_lineage(packet_output_fingerprint=HEX64_E)
        item_lineage = _make_lineage(packet_output_fingerprint=HEX64_F)
        item = _make_evidence_item(regime_context=regime_ctx, lineage=item_lineage)
        qwen_input = _make_qwen_input(item=item, lineage=item_lineage)
        manifest = CandidateEvidenceManifest(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            item_count=1,
            qwen_input_count=1,
            output_fingerprint=HEX64_E,
            lineage=packet_lineage,
            reason_counts={"POSITIVE_20D_MOMENTUM": 1},
            market_regime=MarketRegime.RISK_ON,
            network_calls=0,
        )
        packet = CandidateEvidencePacket(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            items=[item],
            qwen_inputs=[qwen_input],
            market_regime=regime_ctx,
            lineage=packet_lineage,
            warnings=[],
            errors=[],
            output_fingerprint=HEX64_E,
            manifest=manifest,
        )
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="LINEAGE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_item_regime_mismatch_fails_closed(self):
        packet_regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        item_regime_ctx = _make_regime_context(MarketRegime.NEUTRAL)
        lineage = _make_lineage()
        item = _make_evidence_item(regime_context=item_regime_ctx, lineage=lineage)
        qwen_input = _make_qwen_input(item=item, lineage=lineage)
        manifest = CandidateEvidenceManifest(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            item_count=1,
            qwen_input_count=1,
            output_fingerprint=HEX64_E,
            lineage=lineage,
            reason_counts={"POSITIVE_20D_MOMENTUM": 1},
            market_regime=MarketRegime.RISK_ON,
            network_calls=0,
        )
        packet = CandidateEvidencePacket(
            packet_id="test-packet-001",
            schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
            strategy_id="MOMENTUM",
            as_of_date=AS_OF_DATE,
            created_at=CREATED_AT,
            status=CandidateEvidenceStatus.PASS,
            items=[item],
            qwen_inputs=[qwen_input],
            market_regime=packet_regime_ctx,
            lineage=lineage,
            warnings=[],
            errors=[],
            output_fingerprint=HEX64_E,
            manifest=manifest,
        )
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="LINEAGE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)

    def test_manifest_not_pass_fails_closed(self):
        packet = _make_evidence_packet(manifest_status=CandidateEvidenceStatus.FAIL)
        builder = _make_builder()
        with pytest.raises(TargetWeightBuildError, match="CANDIDATE_EVIDENCE_NOT_PASS"):
            builder.build(packet=packet, now=CREATED_AT)


class TestConstraintEnforcement:
    """Tests for portfolio constraint enforcement."""

    def test_position_max_weight_cap(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        item = _make_evidence_item(
            symbol="005930",
            name="Samsung",
            rank=1,
            composite_score=Decimal("1.0"),
            regime_context=regime_ctx,
            lineage=lineage,
            sector="TECH",
            theme="SEMICONDUCTOR",
        )
        packet = _make_evidence_packet(items=[item], regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert proposal.target_weight <= snapshot.constraints.max_position_weight

    def test_sector_concentration_cap(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        items = [
            _make_evidence_item(
                symbol=f"{i:06d}",
                name=f"Stock {i}",
                rank=i + 1,
                composite_score=Decimal("0.8"),
                regime_context=regime_ctx,
                lineage=lineage,
                sector="SAME_SECTOR",
                theme=f"THEME_{i}",
            )
            for i in range(3)
        ]
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        sector_weights: dict[str, Decimal] = {}
        for proposal in snapshot.proposals:
            sector_weights[proposal.sector] = (
                sector_weights.get(proposal.sector, Decimal("0")) + proposal.target_weight
            )
        for sector, weight in sector_weights.items():
            assert weight <= snapshot.constraints.max_sector_weight + Decimal("0.0001")

    def test_theme_concentration_cap(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        items = [
            _make_evidence_item(
                symbol=f"{i:06d}",
                name=f"Stock {i}",
                rank=i + 1,
                composite_score=Decimal("0.8"),
                regime_context=regime_ctx,
                lineage=lineage,
                sector=f"SECTOR_{i}",
                theme="SAME_THEME",
            )
            for i in range(3)
        ]
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        theme_weights: dict[str, Decimal] = {}
        for proposal in snapshot.proposals:
            theme_weights[proposal.theme] = (
                theme_weights.get(proposal.theme, Decimal("0")) + proposal.target_weight
            )
        for theme, weight in theme_weights.items():
            assert weight <= snapshot.constraints.max_theme_weight + Decimal("0.0001")

    def test_liquidity_cap_applied(self):
        constraints = SizingConstraint(
            portfolio_value_krw=Decimal("100000000"),
            max_position_weight=Decimal("0.15"),
            liquidity_cap_pct_of_trading_value=Decimal("0.01"),
        )
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        item = _make_evidence_item(
            symbol="005930",
            name="Samsung",
            rank=1,
            composite_score=Decimal("1.0"),
            regime_context=regime_ctx,
            lineage=lineage,
            sector="TECH",
            theme="SEMICONDUCTOR",
            trading_value="500000000",
        )
        packet = _make_evidence_packet(items=[item], regime=MarketRegime.RISK_ON)
        builder = _make_builder(constraints=constraints)
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            assert proposal.target_weight <= Decimal("0.05") + Decimal("0.0001")
            assert AllocationReasonCode.LIQUIDITY_CAP_APPLIED in proposal.allocation_reason_codes

    def test_min_cash_buffer_reserved(self):
        regime_ctx = _make_regime_context(MarketRegime.RISK_ON)
        lineage = _make_lineage()
        items = _make_multiple_items(10, regime_context=regime_ctx, lineage=lineage)
        packet = _make_evidence_packet(items=items, regime=MarketRegime.RISK_ON)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.cash_weight >= snapshot.constraints.min_cash_weight


class TestNoNetworkCalls:
    """Tests verifying no network calls are made."""

    def test_output_manifest_network_calls_zero(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.manifest.network_calls == 0

    def test_no_network_calls_propagated_from_evidence(self):
        packet = _make_evidence_packet(network_calls=0)
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot.manifest.network_calls == 0


class TestNoExecutableFields:
    """Tests verifying no executable order fields are present in output."""

    def test_proposals_have_no_order_fields(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for proposal in snapshot.proposals:
            dump = proposal.model_dump(mode="json")
            assert "quantity" not in dump
            assert "qty" not in dump
            assert "order_price" not in dump
            assert "broker_order_id" not in dump

    def test_decision_evidence_has_no_order_fields(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot = builder.build(packet=packet, now=CREATED_AT)
        for evidence in snapshot.decision_evidence:
            dump = evidence.model_dump(mode="json")
            assert "quantity" not in dump
            assert "qty" not in dump
            assert "order_price" not in dump
            assert "broker_order_id" not in dump


class TestDeterministicOutput:
    """Tests verifying deterministic output for identical inputs."""

    def test_same_input_produces_same_output_fingerprint(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot1 = builder.build(packet=packet, now=CREATED_AT)
        snapshot2 = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot1.output_fingerprint == snapshot2.output_fingerprint

    def test_same_input_produces_same_weights(self):
        packet = _make_evidence_packet()
        builder = _make_builder()
        snapshot1 = builder.build(packet=packet, now=CREATED_AT)
        snapshot2 = builder.build(packet=packet, now=CREATED_AT)
        assert snapshot1.target_weight_sum == snapshot2.target_weight_sum
        assert snapshot1.cash_weight == snapshot2.cash_weight
        assert len(snapshot1.proposals) == len(snapshot2.proposals)
        for p1, p2 in zip(snapshot1.proposals, snapshot2.proposals):
            assert p1.target_weight == p2.target_weight
            assert p1.symbol == p2.symbol
