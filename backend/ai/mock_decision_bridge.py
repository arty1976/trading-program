"""P5G Mock AI Decision Bridge.

Produces deterministic mock AI decisions from TargetWeights and
CandidateEvidence without any OpenRouter API calls.
Enforces network_calls=0 and fail-closed lineage validation.
No live_approval or live_auto mode activation.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Callable
from zoneinfo import ZoneInfo

from backend.ai.candidate_evidence_models import (
    CandidateEvidencePacket,
    CandidateEvidenceStatus,
)
from backend.ai.decision_bridge_models import (
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
    TargetWeightBoundedDecision,
    assert_decision_bridge_safe,
)
from backend.config import Settings, get_settings
from backend.logging_utils import get_logger
from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    TargetWeightProposal,
)

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


class MockDecisionBridgeError(RuntimeError):
    """Raised when the mock bridge must fail closed."""


class MockAIDecisionBridge:
    """Deterministic mock AI Decision Bridge.

    Produces mock decisions from TargetWeights and CandidateEvidence
    without any network calls. Enforces fail-closed lineage validation.
    Never activates live_approval or live_auto modes.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.now_provider = now_provider or (lambda: datetime.now(KST))
        self._network_calls = 0

    @property
    def network_calls(self) -> int:
        """Total network calls made. Always 0 for mock bridge."""
        return self._network_calls

    def generate_mock_decision(
        self,
        *,
        target_snapshot: PortfolioTargetSnapshot,
        candidate_packet: CandidateEvidencePacket | None = None,
        symbol: str | None = None,
    ) -> AIDecisionBridgeResult:
        """Generate a deterministic mock AI decision.

        Validates input lineage chain and produces an AIDecisionBridgeResult.
        If lineage is broken, returns FAIL result (fail-closed).

        Args:
            target_snapshot: Validated portfolio target weight snapshot.
            candidate_packet: Optional candidate evidence packet for lineage validation.
            symbol: Optional symbol to select. Defaults to highest-ranked proposal.

        Returns:
            AIDecisionBridgeResult with PASS or FAIL status.
            network_calls is always 0.
        """
        self._network_calls = 0

        # Fail-closed: reject live modes
        if self.settings.TRADING_MODE in ("live_approval", "live_auto"):
            return self._fail_result(
                code=AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED,
                error=(
                    f"Mock bridge does not support {self.settings.TRADING_MODE} mode; "
                    "live_approval and live_auto are explicitly blocked"
                ),
                target_snapshot=target_snapshot,
            )

        # Fail-closed: validate target snapshot
        try:
            self._validate_target_snapshot(target_snapshot)
        except MockDecisionBridgeError as exc:
            return self._fail_result(
                code=AIDecisionBridgeReasonCode.TARGET_SNAPSHOT_NOT_PASS,
                error=str(exc),
                target_snapshot=target_snapshot,
            )

        # Fail-closed: validate candidate packet lineage if provided
        if candidate_packet is not None:
            try:
                self._validate_candidate_packet(candidate_packet, target_snapshot)
            except MockDecisionBridgeError as exc:
                return self._fail_result(
                    code=AIDecisionBridgeReasonCode.LINEAGE_MISMATCH,
                    error=str(exc),
                    target_snapshot=target_snapshot,
                )

        # Select proposal for the symbol
        proposal = self._select_proposal(target_snapshot, symbol)
        if proposal is None:
            return self._fail_result(
                code=AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED,
                error=f"Symbol {symbol} not found in target proposals",
                target_snapshot=target_snapshot,
            )

        # Generate deterministic mock decision
        try:
            decision = self._build_mock_decision(
                proposal=proposal,
                target_snapshot=target_snapshot,
            )
        except Exception as exc:
            return self._fail_result(
                code=AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED,
                error=f"Mock decision generation failed: {exc}",
                target_snapshot=target_snapshot,
            )

        logger.info(
            "Mock AI Decision Bridge generated decision: "
            "symbol=%s, decision=%s, network_calls=0",
            decision.symbol,
            decision.decision,
        )

        return AIDecisionBridgeResult(
            status=AIDecisionBridgeStatus.PASS,
            decision=decision,
            reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
            network_calls=0,
            safe_event=self._safe_event(
                target_snapshot=target_snapshot,
                status=AIDecisionBridgeStatus.PASS,
                reason_codes=[AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS],
                symbol=decision.symbol,
                target_weight=decision.target_weight,
            ),
        )

    def _validate_target_snapshot(
        self,
        snapshot: PortfolioTargetSnapshot,
    ) -> None:
        """Validate target snapshot is usable. Raises on failure."""
        if snapshot.status is not PortfolioTargetStatus.PASS:
            raise MockDecisionBridgeError(
                f"Target snapshot status is {snapshot.status.value}, not PASS"
            )
        if snapshot.warnings:
            raise MockDecisionBridgeError(
                "Target snapshot contains warnings"
            )
        if snapshot.errors:
            raise MockDecisionBridgeError(
                "Target snapshot contains errors"
            )
        if snapshot.manifest.network_calls != 0:
            raise MockDecisionBridgeError(
                "Target snapshot manifest has non-zero network_calls"
            )
        # Validate lineage fingerprint chain
        if snapshot.lineage.target_output_fingerprint != snapshot.output_fingerprint:
            raise MockDecisionBridgeError(
                "Target snapshot lineage output fingerprint mismatch"
            )
        for proposal in snapshot.proposals:
            if proposal.lineage != snapshot.lineage:
                raise MockDecisionBridgeError(
                    f"Proposal {proposal.symbol} lineage does not match snapshot lineage"
                )
        for evidence in snapshot.decision_evidence:
            if evidence.lineage != snapshot.lineage:
                raise MockDecisionBridgeError(
                    f"Decision evidence {evidence.evidence_id} lineage "
                    "does not match snapshot lineage"
                )

    def _validate_candidate_packet(
        self,
        packet: CandidateEvidencePacket,
        target_snapshot: PortfolioTargetSnapshot,
    ) -> None:
        """Validate candidate packet lineage chain against target snapshot."""
        if packet.status is not CandidateEvidenceStatus.PASS:
            raise MockDecisionBridgeError(
                f"Candidate packet status is {packet.status.value}, not PASS"
            )
        if packet.manifest.network_calls != 0:
            raise MockDecisionBridgeError(
                "Candidate packet manifest has non-zero network_calls"
            )
        # Validate lineage chain: universe -> factor -> candidate -> target
        if (
            packet.lineage.universe_snapshot_id
            != target_snapshot.lineage.universe_snapshot_id
        ):
            raise MockDecisionBridgeError(
                "Universe snapshot ID mismatch between candidate packet and target"
            )
        if (
            packet.lineage.universe_output_fingerprint
            != target_snapshot.lineage.universe_output_fingerprint
        ):
            raise MockDecisionBridgeError(
                "Universe output fingerprint mismatch between candidate packet and target"
            )
        if (
            packet.lineage.factor_snapshot_id
            != target_snapshot.lineage.factor_snapshot_id
        ):
            raise MockDecisionBridgeError(
                "Factor snapshot ID mismatch between candidate packet and target"
            )
        if (
            packet.lineage.factor_output_fingerprint
            != target_snapshot.lineage.factor_output_fingerprint
        ):
            raise MockDecisionBridgeError(
                "Factor output fingerprint mismatch between candidate packet and target"
            )
        if packet.packet_id != target_snapshot.lineage.candidate_packet_id:
            raise MockDecisionBridgeError(
                "Candidate packet ID mismatch with target lineage"
            )
        if (
            packet.output_fingerprint
            != target_snapshot.lineage.candidate_output_fingerprint
        ):
            raise MockDecisionBridgeError(
                "Candidate output fingerprint mismatch with target lineage"
            )

    def _select_proposal(
        self,
        snapshot: PortfolioTargetSnapshot,
        symbol: str | None,
    ) -> TargetWeightProposal | None:
        """Select a proposal by symbol, or return the highest-ranked one."""
        if symbol is not None:
            for proposal in snapshot.proposals:
                if proposal.symbol == symbol:
                    return proposal
            return None
        # Default: return highest-ranked proposal (rank=1)
        return sorted(snapshot.proposals, key=lambda p: (p.rank, p.symbol))[0]

    def _build_mock_decision(
        self,
        *,
        proposal: TargetWeightProposal,
        target_snapshot: PortfolioTargetSnapshot,
    ) -> TargetWeightBoundedDecision:
        """Build a deterministic mock decision from a target weight proposal."""
        now = self._now()
        valid_until = now + timedelta(seconds=self.settings.AI_DECISION_TTL_SECONDS)

        # Deterministic decision based on target weight
        if proposal.target_weight > 0:
            decision_type = "BUY"
            confidence = Decimal("0.85")
        elif proposal.target_weight == 0:
            decision_type = "EXIT"
            confidence = Decimal("0.90")
        else:
            decision_type = "HOLD"
            confidence = Decimal("0.75")

        # Use proposal's source reason codes (deterministic)
        reason_codes = list(proposal.source_reason_codes[:5])
        if not reason_codes:
            reason_codes = ["MOCK_DECISION_DETERMINISTIC"]

        return TargetWeightBoundedDecision(
            symbol=proposal.symbol,
            name=proposal.name,
            strategy_id=target_snapshot.strategy_id,
            decision=decision_type,
            confidence=confidence,
            target_weight=proposal.target_weight,
            max_order_value=int(self.settings.MAX_SINGLE_ORDER_VALUE_KRW),
            reason_codes=reason_codes,
            risk_notes=list(proposal.risk_notes),
            invalidate_if=["DATA_QUALITY_FAILURE", "SIGNAL_TTL_EXPIRED"],
            reason_text=(
                f"Mock deterministic decision: {decision_type} based on "
                f"target_weight={proposal.target_weight}"
            ),
            valid_until=valid_until,
            lineage=target_snapshot.lineage,
        )

    def _now(self) -> datetime:
        now = self.now_provider()
        if (
            not isinstance(now, datetime)
            or now.tzinfo is None
            or now.utcoffset() is None
        ):
            raise ValueError("now_provider must return a timezone-aware datetime")
        return now.astimezone(KST)

    def _fail_result(
        self,
        *,
        code: AIDecisionBridgeReasonCode,
        error: str,
        target_snapshot: PortfolioTargetSnapshot,
    ) -> AIDecisionBridgeResult:
        """Build a fail-closed result."""
        logger.warning("Mock AI Decision Bridge fail-closed: %s", error)
        return AIDecisionBridgeResult(
            status=AIDecisionBridgeStatus.FAIL,
            reason_codes=[code],
            errors=[error],
            network_calls=0,
            safe_event=self._safe_event(
                target_snapshot=target_snapshot,
                status=AIDecisionBridgeStatus.FAIL,
                reason_codes=[code],
                symbol=None,
                target_weight=None,
            ),
        )

    def _safe_event(
        self,
        *,
        target_snapshot: PortfolioTargetSnapshot,
        status: AIDecisionBridgeStatus,
        reason_codes: list[AIDecisionBridgeReasonCode],
        symbol: str | None,
        target_weight: Decimal | None,
    ) -> dict[str, Any]:
        """Build a safe event dict for audit logging."""
        event = {
            "schema_version": "p5g.mock.v1",
            "status": status.value,
            "reason_codes": [code.value for code in reason_codes],
            "target_snapshot_id": target_snapshot.snapshot_id,
            "strategy_id": target_snapshot.strategy_id,
            "as_of_date": target_snapshot.as_of_date.isoformat(),
            "target_output_fingerprint": target_snapshot.output_fingerprint,
            "symbol": symbol,
            "target_weight": target_weight,
            "network_calls": 0,
            "source": "mock_decision_bridge",
        }
        assert_decision_bridge_safe(event)
        return event
