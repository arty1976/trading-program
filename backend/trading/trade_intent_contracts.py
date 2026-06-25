"""Fail-closed P5H trade-intent gates."""

from __future__ import annotations

from backend.ai.decision_bridge_models import (
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
)
from backend.portfolio.models import PortfolioStateSnapshot
from backend.strategy.target_weight_models import PortfolioTargetSnapshot
from backend.trading.trade_intent_models import (
    TradeIntentReasonCode,
    TradeIntentSnapshot,
    TradeIntentStatus,
    assert_trade_intent_safe,
)


class TradeIntentUnusableError(RuntimeError):
    """Raised when a trade-intent snapshot cannot move to candidate-order build."""


def assert_trade_intent_ready_for_candidate_order_builder(
    snapshot: TradeIntentSnapshot,
) -> None:
    assert_trade_intent_safe(snapshot.model_dump(mode="json"))
    if snapshot.status is not TradeIntentStatus.PASS:
        raise TradeIntentUnusableError(TradeIntentReasonCode.TRADE_INTENT_READY.value)
    if snapshot.errors or snapshot.warnings:
        raise TradeIntentUnusableError(TradeIntentReasonCode.TRADE_INTENT_READY.value)
    if snapshot.manifest.network_calls != 0:
        raise TradeIntentUnusableError(
            TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
        )
    if snapshot.lineage.intent_output_fingerprint != snapshot.output_fingerprint:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.manifest.output_fingerprint != snapshot.output_fingerprint:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    for delta in snapshot.deltas:
        if delta.lineage != snapshot.lineage:
            raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)


def assert_trade_intent_matches_inputs(
    *,
    snapshot: TradeIntentSnapshot,
    target_snapshot: PortfolioTargetSnapshot,
    bridge_result: AIDecisionBridgeResult,
    portfolio_state: PortfolioStateSnapshot,
) -> None:
    assert_trade_intent_ready_for_candidate_order_builder(snapshot)
    if bridge_result.status is not AIDecisionBridgeStatus.PASS or bridge_result.decision is None:
        raise TradeIntentUnusableError(TradeIntentReasonCode.AI_BRIDGE_NOT_PASS.value)
    if snapshot.as_of_date != target_snapshot.as_of_date:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.as_of_date != portfolio_state.as_of_date:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.strategy_id != target_snapshot.strategy_id:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.lineage.target_snapshot_id != target_snapshot.snapshot_id:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.lineage.target_output_fingerprint != target_snapshot.output_fingerprint:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.lineage.portfolio_state_snapshot_id != portfolio_state.snapshot_id:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    if snapshot.lineage.portfolio_state_output_fingerprint != portfolio_state.output_fingerprint:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
    symbols = {delta.symbol for delta in snapshot.deltas}
    if bridge_result.decision.symbol not in symbols:
        raise TradeIntentUnusableError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
