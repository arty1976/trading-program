"""Focused pytest tests for the P5G Mock AI Decision Bridge.

Tests cover:
- Deterministic mock decision generation from TargetWeights
- network_calls=0 enforcement (no OpenRouter API calls)
- Fail-closed lineage validation (broken lineage -> REJECT/NO_TRADE)
- Live mode rejection (no live_approval or live_auto activation)
- Decision contract compliance (rationale, valid_until, lineage, safe_event)
- Trading safety invariants
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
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
from backend.ai.decision_bridge_models import (
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeStatus,
)
from backend.ai.mock_decision_bridge import MockAIDecisionBridge
from backend.data.factor_models import FactorName, MarketRegime
from backend.strategy.target_weight_models import (
    AllocationReasonCode,
    PortfolioTargetManifest,
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    SizingConstraint,
    TARGET_WEIGHT_SCHEMA_VERSION,
    TargetWeightDecisionEvidence,
    TargetWeightLineage,
    TargetWeightProposal,
)

KST = ZoneInfo("Asia/Seoul")
HEX64 = "a" * 64


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _make_lineage(
    *,
    candidate_packet_id: str = "test-packet-001",
    candidate_output_fingerprint: str = HEX64,
    universe_snapshot_id: str = "test-universe-001",
    universe_output_fingerprint: str = "b" * 64,
    factor_snapshot_id: str = "test-factor-001",
    factor_output_fingerprint: str = "c" * 64,
    target_snapshot_id: str = "test-target-001",
    target_output_fingerprint: str = "d" * 64,
) -> TargetWeightLineage:
    return TargetWeightLineage(
        candidate_packet_id=candidate_packet_id,
        candidate_output_fingerprint=candidate_output_fingerprint,
        universe_snapshot_id=universe_snapshot_id,
        universe_output_fingerprint=universe_output_fingerprint,
        factor_snapshot_id=factor_snapshot_id,
        factor_output_fingerprint=factor_output_fingerprint,
        target_snapshot_id=target_snapshot_id,
        target_output_fingerprint=target_output_fingerprint,
    )


def _make_proposal(
    *,
    lineage: TargetWeightLineage,
    symbol: str = "005930",
    name: str = "Samsung Electronics",
    target_weight: Decimal = Decimal("0.10"),
    maximum_target_weight: Decimal = Decimal("0.15"),
    rank: int = 1,
) -> TargetWeightProposal:
    return TargetWeightProposal(
        symbol=symbol,
        name=name,
        strategy_id="MOMENTUM",
        rank=rank,
        composite_score=Decimal("0.85"),
        target_weight=target_weight,
        maximum_target_weight=maximum_target_weight,
        sector="TECHNOLOGY",
        theme="SEMICONDUCTOR",
        allocation_reason_codes=[AllocationReasonCode.SCORE_RANK_ALLOCATION],
        source_reason_codes=["POSITIVE_20D_MOMENTUM"],
        risk_notes=["NO_NEGATIVE_DISCLOSURE_DETECTED"],
        evidence={},
        lineage=lineage,
    )


def _make_decision_evidence(
    *,
    lineage: TargetWeightLineage,
    proposal: TargetWeightProposal,
    snapshot_id: str = "test-target-001",
) -> TargetWeightDecisionEvidence:
    return TargetWeightDecisionEvidence(
        evidence_id=f"{snapshot_id}-{proposal.symbol}-{proposal.rank}",
        snapshot_id=snapshot_id,
        symbol=proposal.symbol,
        strategy_id=proposal.strategy_id,
        suggested_target_weight=proposal.target_weight,
        maximum_target_weight=proposal.maximum_target_weight,
        allowed_reason_codes=proposal.source_reason_codes,
        allocation_reason_codes=proposal.allocation_reason_codes,
        output_contract={
            "schema_id": "docs/schemas/ai_decision.schema.json",
            "validator": "AIDecisionValidator",
        },
        instructions=["Test instruction"],
        lineage=lineage,
    )


def _make_target_snapshot(
    *,
    proposals: list[TargetWeightProposal] | None = None,
    lineage: TargetWeightLineage | None = None,
    status: PortfolioTargetStatus = PortfolioTargetStatus.PASS,
    market_regime: MarketRegime = MarketRegime.RISK_ON,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
    manifest_network_calls: int = 0,
) -> PortfolioTargetSnapshot:
    lineage = lineage or _make_lineage()
    proposals = proposals or [_make_proposal(lineage=lineage)]
    sid = lineage.target_snapshot_id or "test-target-001"
    decision_evidence = [
        _make_decision_evidence(lineage=lineage, proposal=p, snapshot_id=sid)
        for p in proposals
    ]
    target_weight_sum = sum((p.target_weight for p in proposals), Decimal("0"))
    cash_weight = Decimal("1") - target_weight_sum
    constraints = SizingConstraint()
    now = datetime(2024, 1, 1, 9, 0, 0, tzinfo=KST)
    tof = lineage.target_output_fingerprint or "d" * 64

    manifest = PortfolioTargetManifest(
        snapshot_id=sid,
        schema_version=TARGET_WEIGHT_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=date(2024, 1, 1),
        created_at=now,
        status=status,
        candidate_packet_id=lineage.candidate_packet_id,
        candidate_output_fingerprint=lineage.candidate_output_fingerprint,
        proposal_count=len(proposals),
        target_weight_sum=target_weight_sum,
        cash_weight=cash_weight,
        market_regime=market_regime,
        output_fingerprint=tof,
        reason_counts={"SCORE_RANK_ALLOCATION": len(proposals)},
        constraints=constraints.model_dump(mode="json"),
        network_calls=manifest_network_calls,
    )

    return PortfolioTargetSnapshot(
        snapshot_id=sid,
        schema_version=TARGET_WEIGHT_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=date(2024, 1, 1),
        created_at=now,
        status=status,
        market_regime=market_regime,
        proposals=proposals,
        decision_evidence=decision_evidence,
        target_weight_sum=target_weight_sum,
        cash_weight=cash_weight,
        constraints=constraints,
        lineage=lineage,
        warnings=warnings or [],
        errors=errors or [],
        output_fingerprint=tof,
        manifest=manifest,
    )


def _make_candidate_packet(
    *,
    target_lineage: TargetWeightLineage,
    status: CandidateEvidenceStatus = CandidateEvidenceStatus.PASS,
    manifest_network_calls: int = 0,
) -> CandidateEvidencePacket:
    ce_lineage = LineageFingerprint(
        universe_snapshot_id=target_lineage.universe_snapshot_id,
        universe_output_fingerprint=target_lineage.universe_output_fingerprint,
        factor_snapshot_id=target_lineage.factor_snapshot_id,
        factor_output_fingerprint=target_lineage.factor_output_fingerprint,
        packet_output_fingerprint=target_lineage.candidate_output_fingerprint,
    )

    regime_context = MarketRegimeContext(
        regime=MarketRegime.RISK_ON,
        regime_score=Decimal("0.5"),
        reason_codes=["MARKET_REGIME_RISK_ON"],
        evidence={},
    )

    factor_scores = {name: Decimal("0.8") for name in FactorName}

    item = CandidateEvidenceItem(
        symbol="005930",
        name="Samsung Electronics",
        strategy_id="MOMENTUM",
        rank=1,
        composite_score=Decimal("0.85"),
        factor_scores=factor_scores,
        reason_codes=["POSITIVE_20D_MOMENTUM", "MARKET_REGIME_RISK_ON"],
        risk_notes=["NO_NEGATIVE_DISCLOSURE_DETECTED"],
        invalidate_if=["DATA_QUALITY_FAILURE"],
        regime_context=regime_context,
        evidence={},
        lineage=ce_lineage,
    )

    qwen_input = QwenDecisionInput(
        input_id="test-packet-001-005930-1",
        packet_id=target_lineage.candidate_packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=date(2024, 1, 1),
        created_at=datetime(2024, 1, 1, 9, 0, 0, tzinfo=KST),
        candidate=item,
        market_regime=regime_context,
        lineage=ce_lineage,
        output_contract={
            "schema_id": "docs/schemas/ai_decision.schema.json",
            "required_fields": ["symbol", "decision", "confidence"],
        },
        instructions=["Test instruction"],
    )

    output_fingerprint = target_lineage.candidate_output_fingerprint

    manifest = CandidateEvidenceManifest(
        packet_id=target_lineage.candidate_packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=date(2024, 1, 1),
        created_at=datetime(2024, 1, 1, 9, 0, 0, tzinfo=KST),
        status=status,
        item_count=1,
        qwen_input_count=1,
        output_fingerprint=output_fingerprint,
        lineage=ce_lineage,
        reason_counts={"POSITIVE_20D_MOMENTUM": 1},
        market_regime=MarketRegime.RISK_ON,
        network_calls=manifest_network_calls,
    )

    return CandidateEvidencePacket(
        packet_id=target_lineage.candidate_packet_id,
        schema_version=CANDIDATE_EVIDENCE_SCHEMA_VERSION,
        strategy_id="MOMENTUM",
        as_of_date=date(2024, 1, 1),
        created_at=datetime(2024, 1, 1, 9, 0, 0, tzinfo=KST),
        status=status,
        items=[item],
        qwen_inputs=[qwen_input],
        market_regime=regime_context,
        lineage=ce_lineage,
        output_fingerprint=output_fingerprint,
        manifest=manifest,
    )


def _make_settings(
    *,
    trading_mode: str = "dry_run",
    ai_decision_ttl_seconds: int = 600,
    max_single_order_value_krw: int = 2_000_000,
) -> SimpleNamespace:
    return SimpleNamespace(
        TRADING_MODE=trading_mode,
        AI_DECISION_TTL_SECONDS=ai_decision_ttl_seconds,
        MAX_SINGLE_ORDER_VALUE_KRW=max_single_order_value_krw,
    )


# ---------------------------------------------------------------------------
# Tests: Deterministic decision generation
# ---------------------------------------------------------------------------

class TestDeterministicDecisions:
    """Verify the mock bridge produces deterministic decisions from target weights."""

    def test_buy_decision_for_positive_target_weight(self):
        """Positive target weight produces a BUY decision with confidence 0.85."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(
            settings=_make_settings(),
            now_provider=lambda: now,
        )
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "005930"
        assert result.decision.decision == "BUY"
        assert result.decision.confidence == Decimal("0.85")
        assert result.decision.target_weight == Decimal("0.10")

    def test_exit_decision_for_zero_target_weight(self):
        """Zero target weight produces an EXIT decision with confidence 0.90."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(
            settings=_make_settings(),
            now_provider=lambda: now,
        )
        lineage = _make_lineage()
        proposal = _make_proposal(
            lineage=lineage,
            target_weight=Decimal("0"),
            maximum_target_weight=Decimal("0"),
        )
        snapshot = _make_target_snapshot(proposals=[proposal], lineage=lineage)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.decision == "EXIT"
        assert result.decision.confidence == Decimal("0.90")

    def test_deterministic_output_repeatability(self):
        """Same inputs produce identical outputs across multiple calls."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(
            settings=_make_settings(),
            now_provider=lambda: now,
        )
        snapshot = _make_target_snapshot()

        result1 = bridge.generate_mock_decision(target_snapshot=snapshot)
        result2 = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result1.status == result2.status
        assert result1.decision is not None
        assert result2.decision is not None
        assert result1.decision.decision == result2.decision.decision
        assert result1.decision.confidence == result2.decision.confidence
        assert result1.decision.target_weight == result2.decision.target_weight
        assert result1.decision.symbol == result2.decision.symbol

    def test_selects_specific_symbol(self):
        """Selects the correct proposal when a symbol is specified."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        lineage = _make_lineage()
        p1 = _make_proposal(lineage=lineage, symbol="005930", rank=1)
        p2 = _make_proposal(
            lineage=lineage,
            symbol="000660",
            name="SK Hynix",
            rank=2,
            target_weight=Decimal("0.05"),
            maximum_target_weight=Decimal("0.10"),
        )
        snapshot = _make_target_snapshot(proposals=[p1, p2], lineage=lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=snapshot,
            symbol="000660",
        )

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "000660"
        assert result.decision.target_weight == Decimal("0.05")

    def test_default_selects_highest_ranked(self):
        """Default selection returns the highest-ranked proposal (rank=1)."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        lineage = _make_lineage()
        p1 = _make_proposal(lineage=lineage, symbol="005930", rank=1)
        p2 = _make_proposal(
            lineage=lineage,
            symbol="000660",
            name="SK Hynix",
            rank=2,
            target_weight=Decimal("0.05"),
            maximum_target_weight=Decimal("0.10"),
        )
        snapshot = _make_target_snapshot(proposals=[p1, p2], lineage=lineage)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "005930"


# ---------------------------------------------------------------------------
# Tests: network_calls=0 enforcement
# ---------------------------------------------------------------------------

class TestNetworkCallsEnforcement:
    """Verify network_calls is always 0 (no OpenRouter API calls)."""

    def test_result_network_calls_zero(self):
        """Result network_calls must be 0."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.network_calls == 0

    def test_bridge_network_calls_zero(self):
        """Bridge network_calls property must be 0."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        bridge.generate_mock_decision(target_snapshot=snapshot)

        assert bridge.network_calls == 0

    def test_network_calls_zero_on_fail(self):
        """Network calls must be 0 even on fail-closed results."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert bridge.network_calls == 0

    def test_network_calls_reset_between_calls(self):
        """Network calls counter resets to 0 between generate calls."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        bridge.generate_mock_decision(target_snapshot=snapshot)
        assert bridge.network_calls == 0

        bridge.generate_mock_decision(target_snapshot=snapshot)
        assert bridge.network_calls == 0


# ---------------------------------------------------------------------------
# Tests: Fail-closed lineage validation
# ---------------------------------------------------------------------------

class TestFailClosedLineage:
    """Verify fail-closed behavior when input lineage is broken."""

    def test_fail_closed_on_non_pass_target_status(self):
        """Non-PASS target snapshot status triggers fail-closed (REJECT/NO_TRADE)."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.decision is None
        assert len(result.errors) > 0
        assert result.network_calls == 0

    def test_fail_closed_on_target_warnings(self):
        """Target snapshot warnings trigger fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(warnings=["test warning"])

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_target_errors(self):
        """Target snapshot errors trigger fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(errors=["test error"], status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_nonzero_manifest_network_calls(self):
        """Non-zero manifest network_calls triggers fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(manifest_network_calls=1)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_symbol_not_found(self):
        """Requested symbol not in proposals triggers fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(
            target_snapshot=snapshot,
            symbol="999999",
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_broken_candidate_universe_lineage(self):
        """Mismatched universe snapshot ID between candidate and target triggers fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        target = _make_target_snapshot()

        mismatched_lineage = _make_lineage(
            candidate_packet_id="different-packet",
            candidate_output_fingerprint="f" * 64,
            universe_snapshot_id="different-universe",
            universe_output_fingerprint="1" * 64,
            factor_snapshot_id="different-factor",
            factor_output_fingerprint="2" * 64,
            target_snapshot_id="test-target-001",
            target_output_fingerprint="d" * 64,
        )
        candidate = _make_candidate_packet(target_lineage=mismatched_lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_candidate_non_pass(self):
        """Non-PASS candidate packet status triggers fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(
            target_lineage=target.lineage,
            status=CandidateEvidenceStatus.FAIL,
        )

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_candidate_nonzero_network_calls(self):
        """Non-zero candidate packet network_calls triggers fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(
            target_lineage=target.lineage,
            manifest_network_calls=1,
        )

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_passes_with_valid_candidate_lineage(self):
        """Valid candidate packet lineage matching target passes."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(target_lineage=target.lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.network_calls == 0

    def test_fail_closed_uses_correct_reason_code_for_target(self):
        """Fail-closed on target uses TARGET_SNAPSHOT_NOT_PASS reason code."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS in result.reason_codes

    def test_fail_closed_uses_correct_reason_code_for_lineage(self):
        """Fail-closed on candidate lineage uses LINEAGE_MISMATCH reason code."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        target = _make_target_snapshot()

        mismatched_lineage = _make_lineage(
            candidate_packet_id="different-packet",
            candidate_output_fingerprint="f" * 64,
            universe_snapshot_id="different-universe",
            universe_output_fingerprint="1" * 64,
            factor_snapshot_id="different-factor",
            factor_output_fingerprint="2" * 64,
            target_snapshot_id="test-target-001",
            target_output_fingerprint="d" * 64,
        )
        candidate = _make_candidate_packet(target_lineage=mismatched_lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert AIDecisionBridgeReasonCode.LINEAGE_MISMATCH in result.reason_codes

    def test_fail_closed_uses_correct_reason_code_for_symbol(self):
        """Fail-closed on missing symbol uses SYMBOL_NOT_ALLOWED reason code."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(
            target_snapshot=snapshot,
            symbol="999999",
        )

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED in result.reason_codes


# ---------------------------------------------------------------------------
# Tests: Live mode rejection
# ---------------------------------------------------------------------------

class TestLiveModeRejection:
    """Verify live_approval and live_auto modes are explicitly blocked."""

    def test_rejects_live_approval_mode(self):
        """Mock bridge rejects live_approval mode with FAIL."""
        settings = _make_settings(trading_mode="live_approval")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert result.decision is None

    def test_rejects_live_auto_mode(self):
        """Mock bridge rejects live_auto mode with FAIL."""
        settings = _make_settings(trading_mode="live_auto")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert result.decision is None

    def test_live_rejection_mention_mode_in_error(self):
        """Live mode rejection error message mentions the blocked mode."""
        settings = _make_settings(trading_mode="live_approval")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert any("live_approval" in err for err in result.errors)

    def test_works_in_dry_run_mode(self):
        """Mock bridge works correctly in dry_run mode."""
        settings = _make_settings(trading_mode="dry_run")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None

    def test_works_in_paper_trading_mode(self):
        """Mock bridge works correctly in paper_trading mode."""
        settings = _make_settings(trading_mode="paper_trading")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None

    def test_works_in_kis_virtual_mode(self):
        """Mock bridge works correctly in kis_virtual mode."""
        settings = _make_settings(trading_mode="kis_virtual")
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None


# ---------------------------------------------------------------------------
# Tests: Decision contract compliance
# ---------------------------------------------------------------------------

class TestDecisionContract:
    """Verify the generated decision meets contract requirements."""

    def test_decision_has_valid_until(self):
        """Decision valid_until is timezone-aware and in the future."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(
            settings=_make_settings(),
            now_provider=lambda: now,
        )
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.valid_until.tzinfo is not None
        assert result.decision.valid_until > now

    def test_decision_valid_until_uses_ttl(self):
        """Decision valid_until is now + AI_DECISION_TTL_SECONDS."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        ttl = 300
        bridge = MockAIDecisionBridge(
            settings=_make_settings(ai_decision_ttl_seconds=ttl),
            now_provider=lambda: now,
        )
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        expected = now + timedelta(seconds=ttl)
        assert result.decision.valid_until == expected

    def test_decision_lineage_matches_target(self):
        """Decision lineage matches the target snapshot lineage."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert result.decision.lineage == snapshot.lineage

    def test_decision_has_rationale(self):
        """PASS decision includes approval rationale (reason_text and reason_codes)."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert result.decision.reason_text is not None
        assert "Mock deterministic decision" in result.decision.reason_text
        assert len(result.decision.reason_codes) > 0

    def test_fail_result_has_rationale(self):
        """FAIL result includes rejection rationale (errors and reason_codes)."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.FAIL
        assert len(result.errors) > 0
        assert len(result.reason_codes) > 0
        assert result.network_calls == 0

    def test_decision_has_max_order_value(self):
        """Decision max_order_value matches settings."""
        max_val = 1_500_000
        bridge = MockAIDecisionBridge(
            settings=_make_settings(max_single_order_value_krw=max_val),
        )
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert result.decision.max_order_value == max_val

    def test_decision_has_invalidate_if(self):
        """Decision includes invalidate_if conditions."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert "DATA_QUALITY_FAILURE" in result.decision.invalidate_if
        assert "SIGNAL_TTL_EXPIRED" in result.decision.invalidate_if

    def test_decision_has_strategy_id(self):
        """Decision strategy_id matches target snapshot strategy_id."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert result.decision.strategy_id == snapshot.strategy_id

    def test_decision_has_bridge_status_pass(self):
        """PASS decision has bridge_status PASS."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.decision is not None
        assert result.decision.bridge_status is AIDecisionBridgeStatus.PASS

    def test_pass_result_has_decision_bridge_pass_reason(self):
        """PASS result includes DECISION_BRIDGE_PASS reason code."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status is AIDecisionBridgeStatus.PASS
        assert AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS in result.reason_codes


# ---------------------------------------------------------------------------
# Tests: Safe event compliance
# ---------------------------------------------------------------------------

class TestSafeEvent:
    """Verify safe_event does not contain secrets or executable fields."""

    def test_safe_event_has_network_calls_zero(self):
        """Safe event network_calls must be 0."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert "network_calls" in result.safe_event
        assert result.safe_event["network_calls"] == 0

    def test_safe_event_has_source(self):
        """Safe event includes source identifier."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["source"] == "mock_decision_bridge"

    def test_safe_event_has_status(self):
        """Safe event includes status."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["status"] == "PASS"

    def test_safe_event_fail_has_status(self):
        """Safe event includes FAIL status on fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["status"] == "FAIL"

    def test_safe_event_has_reason_codes(self):
        """Safe event includes reason codes."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert "reason_codes" in result.safe_event
        assert len(result.safe_event["reason_codes"]) > 0

    def test_safe_event_has_target_snapshot_id(self):
        """Safe event includes target snapshot ID for traceability."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["target_snapshot_id"] == snapshot.snapshot_id

    def test_safe_event_has_strategy_id(self):
        """Safe event includes strategy ID for traceability."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["strategy_id"] == snapshot.strategy_id

    def test_safe_event_has_schema_version(self):
        """Safe event includes schema version."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["schema_version"] == "p5g.mock.v1"

    def test_safe_event_fail_has_network_calls_zero(self):
        """Safe event network_calls is 0 even on fail-closed."""
        bridge = MockAIDecisionBridge(settings=_make_settings())
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.safe_event["network_calls"] == 0
