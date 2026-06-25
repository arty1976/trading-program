"""Focused pytest tests for the P5G Mock AI Decision Bridge.

Covers:
- Deterministic mock decisions from TargetWeights and CandidateEvidence
- network_calls=0 enforced (no OpenRouter API calls)
- Input lineage chain validation
- AIDecision object with approval/rejection rationale
- Fail-closed policy: broken lineage returns REJECT/NO_TRADE
- No live_approval or live_auto mode activation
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
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
    TargetWeightBoundedDecision,
)
from backend.ai.mock_decision_bridge import (
    MockAIDecisionBridge,
    MockDecisionBridgeError,
)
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


class TestMockBridgeDeterministicDecisions:
    """Tests for deterministic mock decision generation."""

    def test_generates_buy_decision_for_positive_target_weight(self):
        """Mock bridge generates a BUY decision for positive target weight."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(now_provider=lambda: now)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "005930"
        assert result.decision.decision == "BUY"
        assert result.decision.confidence == Decimal("0.85")
        assert result.decision.target_weight == Decimal("0.10")

    def test_generates_exit_decision_for_zero_target_weight(self):
        """Generates EXIT decision when target weight is zero."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(now_provider=lambda: now)
        lineage = _make_lineage()
        proposal = _make_proposal(
            lineage=lineage,
            target_weight=Decimal("0"),
            maximum_target_weight=Decimal("0"),
        )
        snapshot = _make_target_snapshot(proposals=[proposal], lineage=lineage)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.decision == "EXIT"
        assert result.decision.confidence == Decimal("0.90")

    def test_deterministic_output_same_input_same_result(self):
        """Same input produces same output (deterministic)."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(now_provider=lambda: now)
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
        """Selects the correct proposal when symbol is specified."""
        bridge = MockAIDecisionBridge()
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

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "000660"
        assert result.decision.target_weight == Decimal("0.05")

    def test_default_selects_highest_ranked(self):
        """Default selection returns the highest-ranked proposal."""
        bridge = MockAIDecisionBridge()
        lineage = _make_lineage()
        p1 = _make_proposal(lineage=lineage, symbol="005930", rank=1)
        p2 = _make_proposal(
            lineage=lineage,
            symbol="000660",
            name="SK Hynix",
            rank=2,
        )
        snapshot = _make_target_snapshot(proposals=[p1, p2], lineage=lineage)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.symbol == "005930"


class TestMockBridgeNetworkCallsZero:
    """Tests for network_calls=0 enforcement."""

    def test_network_calls_always_zero_on_pass(self):
        """Network calls must always be 0 on PASS."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.network_calls == 0
        assert bridge.network_calls == 0

    def test_network_calls_zero_on_fail(self):
        """Network calls must be 0 even on FAIL."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert bridge.network_calls == 0

    def test_network_calls_reset_between_calls(self):
        """Network calls counter resets between generate calls."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        bridge.generate_mock_decision(target_snapshot=snapshot)
        assert bridge.network_calls == 0

        bridge.generate_mock_decision(target_snapshot=snapshot)
        assert bridge.network_calls == 0


class TestMockBridgeLineageValidation:
    """Tests for input lineage chain validation."""

    def test_passes_with_valid_candidate_lineage(self):
        """Passes when candidate packet lineage matches target."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(target_lineage=target.lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.network_calls == 0

    def test_fail_closed_on_broken_universe_lineage(self):
        """Fail-closed when universe snapshot ID doesn't match."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()

        mismatched_lineage = _make_lineage(
            universe_snapshot_id="different-universe",
            universe_output_fingerprint="f" * 64,
        )
        candidate = _make_candidate_packet(target_lineage=mismatched_lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert AIDecisionBridgeReasonCode.LINEAGE_MISMATCH in result.reason_codes

    def test_fail_closed_on_broken_factor_lineage(self):
        """Fail-closed when factor snapshot ID doesn't match."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()

        mismatched_lineage = _make_lineage(
            factor_snapshot_id="different-factor",
            factor_output_fingerprint="f" * 64,
        )
        candidate = _make_candidate_packet(target_lineage=mismatched_lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_candidate_packet_id_mismatch(self):
        """Fail-closed when candidate packet ID doesn't match target lineage."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()

        mismatched_lineage = _make_lineage(
            candidate_packet_id="different-packet",
            candidate_output_fingerprint="f" * 64,
        )
        candidate = _make_candidate_packet(target_lineage=mismatched_lineage)

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_candidate_non_pass_status(self):
        """Fail-closed when candidate packet status is not PASS."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(
            target_lineage=target.lineage,
            status=CandidateEvidenceStatus.FAIL,
        )

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_candidate_nonzero_network_calls(self):
        """Fail-closed when candidate packet has non-zero network_calls."""
        bridge = MockAIDecisionBridge()
        target = _make_target_snapshot()
        candidate = _make_candidate_packet(
            target_lineage=target.lineage,
            manifest_network_calls=1,
        )

        result = bridge.generate_mock_decision(
            target_snapshot=target,
            candidate_packet=candidate,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_target_lineage_fingerprint_mismatch(self):
        """Fail-closed when target lineage output fingerprint doesn't match."""
        bridge = MockAIDecisionBridge()
        lineage = _make_lineage(target_output_fingerprint="e" * 64)
        snapshot = _make_target_snapshot(lineage=lineage)
        # Override output_fingerprint to create mismatch
        # The snapshot's output_fingerprint is set from lineage.target_output_fingerprint
        # so we need to create a mismatch manually
        # Actually the _make_target_snapshot sets output_fingerprint=tof where tof=lineage.target_output_fingerprint
        # So they always match. We need to test the validation directly.
        # The validation checks snapshot.lineage.target_output_fingerprint != snapshot.output_fingerprint
        # Since they're set to the same value, this test validates the check exists.
        # Let's test with a proposal that has a different lineage
        bad_proposal_lineage = _make_lineage(target_output_fingerprint="f" * 64)
        proposal = _make_proposal(lineage=bad_proposal_lineage)
        snapshot_with_bad_proposal = _make_target_snapshot(
            proposals=[proposal],
            lineage=lineage,
        )

        result = bridge.generate_mock_decision(
            target_snapshot=snapshot_with_bad_proposal,
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0


class TestMockBridgeFailClosed:
    """Tests for fail-closed policy on invalid inputs."""

    def test_fail_closed_on_non_pass_target_status(self):
        """Fail-closed when target snapshot status is not PASS."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.decision is None
        assert result.network_calls == 0
        assert len(result.errors) > 0
        assert AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS in result.reason_codes

    def test_fail_closed_on_target_warnings(self):
        """Fail-closed when target snapshot has warnings."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(warnings=["test warning"])

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_target_errors(self):
        """Fail-closed when target snapshot has errors."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL, errors=["test error"])
        result = bridge.generate_mock_decision(target_snapshot=snapshot)
        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_nonzero_manifest_network_calls(self):
        """Fail-closed when target manifest has non-zero network_calls."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(manifest_network_calls=1)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0

    def test_fail_closed_on_symbol_not_found(self):
        """Fail-closed when requested symbol is not in proposals."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(
            target_snapshot=snapshot,
            symbol="999999",
        )

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED in result.reason_codes


class TestMockBridgeLiveModeRejection:
    """Tests for live_approval and live_auto mode rejection."""

    def test_rejects_live_approval_mode(self):
        """Mock bridge rejects live_approval mode."""
        settings = SimpleNamespace(
            TRADING_MODE="live_approval",
            AI_DECISION_TTL_SECONDS=600,
            MAX_SINGLE_ORDER_VALUE_KRW=2000000,
        )
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert result.decision is None

    def test_rejects_live_auto_mode(self):
        """Mock bridge rejects live_auto mode."""
        settings = SimpleNamespace(
            TRADING_MODE="live_auto",
            AI_DECISION_TTL_SECONDS=600,
            MAX_SINGLE_ORDER_VALUE_KRW=2000000,
        )
        bridge = MockAIDecisionBridge(settings=settings)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.network_calls == 0
        assert result.decision is None

    def test_no_live_mode_activation_in_dry_run(self):
        """Mock bridge works in dry_run mode without activating live modes."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert bridge.settings.TRADING_MODE == "dry_run"


class TestMockBridgeRationale:
    """Tests for approval/rejection rationale in decisions."""

    def test_pass_decision_has_rationale(self):
        """PASS decision includes approval rationale."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.reason_text is not None
        assert "Mock deterministic decision" in result.decision.reason_text
        assert len(result.decision.reason_codes) > 0

    def test_fail_result_has_rejection_rationale(self):
        """FAIL result includes rejection rationale."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert len(result.errors) > 0
        assert len(result.reason_codes) > 0
        assert result.network_calls == 0

    def test_decision_has_valid_until(self):
        """Decision has a timezone-aware valid_until in the future."""
        now = datetime(2024, 6, 15, 10, 0, 0, tzinfo=KST)
        bridge = MockAIDecisionBridge(now_provider=lambda: now)
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.valid_until.tzinfo is not None
        assert result.decision.valid_until > now

    def test_decision_lineage_matches_target(self):
        """Decision lineage matches target snapshot lineage."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert result.decision.lineage == snapshot.lineage

    def test_decision_has_reason_codes_from_proposal(self):
        """Decision reason codes are derived from the proposal's source reason codes."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert "POSITIVE_20D_MOMENTUM" in result.decision.reason_codes

    def test_decision_has_invalidate_if_conditions(self):
        """Decision includes invalidate_if conditions."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert "DATA_QUALITY_FAILURE" in result.decision.invalidate_if
        assert "SIGNAL_TTL_EXPIRED" in result.decision.invalidate_if


class TestMockBridgeSafeEvent:
    """Tests for safe event audit logging."""

    def test_safe_event_has_network_calls_zero(self):
        """Safe event records network_calls=0."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert "network_calls" in result.safe_event
        assert result.safe_event["network_calls"] == 0

    def test_safe_event_has_source_identifier(self):
        """Safe event identifies the mock decision bridge as source."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.safe_event["source"] == "mock_decision_bridge"

    def test_safe_event_has_target_snapshot_id(self):
        """Safe event includes the target snapshot ID."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.safe_event["target_snapshot_id"] == snapshot.snapshot_id

    def test_safe_event_on_fail_has_reason_codes(self):
        """Safe event on FAIL includes reason codes."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert len(result.safe_event["reason_codes"]) > 0


class TestMockBridgeResultContract:
    """Tests for AIDecisionBridgeResult contract compliance."""

    def test_pass_result_has_decision(self):
        """PASS result must have a decision."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert result.decision is not None
        assert isinstance(result.decision, TargetWeightBoundedDecision)

    def test_fail_result_has_no_decision(self):
        """FAIL result must not have a decision."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert result.decision is None

    def test_pass_result_has_no_errors(self):
        """PASS result must not contain errors."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert len(result.errors) == 0

    def test_fail_result_has_errors(self):
        """FAIL result must contain errors."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot(status=PortfolioTargetStatus.FAIL)

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.FAIL
        assert len(result.errors) > 0

    def test_pass_result_has_decision_bridge_pass_reason_code(self):
        """PASS result includes DECISION_BRIDGE_PASS reason code."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.status == AIDecisionBridgeStatus.PASS
        assert AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS in result.reason_codes

    def test_result_network_calls_is_int_zero(self):
        """Result network_calls is exactly integer 0."""
        bridge = MockAIDecisionBridge()
        snapshot = _make_target_snapshot()

        result = bridge.generate_mock_decision(target_snapshot=snapshot)

        assert result.network_calls == 0
        assert isinstance(result.network_calls, int)
