"""Build P5H trade-intent deltas from P5E/P5F/P5G contracts."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from typing import Any
from zoneinfo import ZoneInfo

from backend.ai.decision_bridge_models import (
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
)
from backend.deterministic_ids import deterministic_evidence_id
from backend.portfolio.models import (
    PortfolioStatePolicy,
    PortfolioStateReasonCode,
    PortfolioStateSnapshot,
    PortfolioStateStatus,
)
from backend.portfolio.state_contracts import (
    PortfolioStateUnusableError,
    assert_portfolio_state_compatible_with_bridge_result,
    assert_portfolio_state_compatible_with_target_snapshot,
)
from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    TargetWeightProposal,
)
from backend.trading.trade_intent_models import (
    TRADE_INTENT_SCHEMA_VERSION,
    TradeIntentDelta,
    TradeIntentLineage,
    TradeIntentManifest,
    TradeIntentPolicy,
    TradeIntentReasonCode,
    TradeIntentSideHint,
    TradeIntentSnapshot,
    TradeIntentStatus,
    assert_trade_intent_safe,
)


KST = ZoneInfo("Asia/Seoul")
WEIGHT_QUANT = Decimal("0.0001")


class TradeIntentBuildError(RuntimeError):
    """Raised when trade-intent delta generation must fail closed."""


class TradeIntentDeltaBuilder:
    def __init__(
        self,
        *,
        policy: TradeIntentPolicy | None = None,
        portfolio_policy: PortfolioStatePolicy | None = None,
    ) -> None:
        self.policy = policy or TradeIntentPolicy()
        self.portfolio_policy = portfolio_policy or PortfolioStatePolicy()

    def build(
        self,
        *,
        target_snapshot: PortfolioTargetSnapshot,
        bridge_result: AIDecisionBridgeResult,
        portfolio_state: PortfolioStateSnapshot,
        now: datetime | None = None,
    ) -> TradeIntentSnapshot:
        created_at = (now or datetime.now(KST)).astimezone(KST)
        self._assert_inputs_usable(
            target_snapshot=target_snapshot,
            bridge_result=bridge_result,
            portfolio_state=portfolio_state,
        )
        assert bridge_result.decision is not None

        proposal = _proposal_for_symbol(
            target_snapshot,
            bridge_result.decision.symbol,
        )
        snapshot_id = deterministic_evidence_id(
            "TID",
            target_snapshot.as_of_date,
            {
                "target": target_snapshot.output_fingerprint,
                "bridge": bridge_result.model_dump(mode="json"),
                "portfolio": portfolio_state.output_fingerprint,
                "policy": self.policy.model_dump(mode="json"),
            },
        )
        base_lineage = _base_lineage(
            target_snapshot=target_snapshot,
            portfolio_state=portfolio_state,
            snapshot_id=snapshot_id,
        )
        current_weight = _current_weight_for(
            portfolio_state=portfolio_state,
            symbol=bridge_result.decision.symbol,
        )
        target_weight = _quantize(bridge_result.decision.target_weight)
        weight_delta = _delta(target_weight - current_weight, self.policy)
        side_hint = _side_hint(
            decision=bridge_result.decision.decision,
            current_weight=current_weight,
            target_weight=target_weight,
            weight_delta=weight_delta,
        )
        _assert_decision_side_matches(
            decision=bridge_result.decision.decision,
            side_hint=side_hint,
        )
        max_notional_hint, cash_impact_hint = _cash_hints(
            side_hint=side_hint,
            weight_delta=weight_delta,
            portfolio_state=portfolio_state,
            portfolio_policy=self.portfolio_policy,
        )
        reason_codes = _reason_codes_for_side(side_hint)
        delta = TradeIntentDelta(
            symbol=bridge_result.decision.symbol,
            name=proposal.name,
            strategy_id=target_snapshot.strategy_id,
            side_hint=side_hint,
            current_weight=current_weight,
            target_weight=target_weight,
            weight_delta=weight_delta,
            max_notional_hint=max_notional_hint,
            cash_impact_hint=cash_impact_hint,
            reason_codes=reason_codes,
            source_reason_codes=bridge_result.decision.reason_codes,
            risk_notes=bridge_result.decision.risk_notes,
            evidence={
                "target_snapshot_id": target_snapshot.snapshot_id,
                "portfolio_state_snapshot_id": portfolio_state.snapshot_id,
                "portfolio_total_equity_krw": portfolio_state.cash.total_equity_krw,
                "current_market_value_krw": _current_market_value_for(
                    portfolio_state=portfolio_state,
                    symbol=bridge_result.decision.symbol,
                ),
                "proposal_rank": proposal.rank,
                "proposal_target_weight": proposal.target_weight,
                "proposal_maximum_target_weight": proposal.maximum_target_weight,
                "min_delta_weight": self.policy.min_delta_weight,
                "cash_buffer_weight": self.portfolio_policy.min_cash_weight,
            },
            lineage=base_lineage,
        )
        output_fingerprint = _output_fingerprint(
            as_of_date=target_snapshot.as_of_date,
            strategy_id=target_snapshot.strategy_id,
            delta=delta,
            lineage=base_lineage,
            policy=self.policy,
            portfolio_policy=self.portfolio_policy,
        )
        lineage = base_lineage.model_copy(
            update={"intent_output_fingerprint": output_fingerprint}
        )
        delta = delta.model_copy(update={"lineage": lineage})
        total_abs_weight_delta = _quantize(abs(delta.weight_delta))
        gross_buy_weight_delta = (
            _quantize(delta.weight_delta)
            if delta.weight_delta > 0
            else Decimal("0.0000")
        )
        gross_sell_weight_delta = (
            _quantize(abs(delta.weight_delta))
            if delta.weight_delta < 0
            else Decimal("0.0000")
        )
        reason_counts = Counter(code.value for code in delta.reason_codes)
        manifest = TradeIntentManifest(
            snapshot_id=snapshot_id,
            strategy_id=target_snapshot.strategy_id,
            as_of_date=target_snapshot.as_of_date,
            created_at=created_at,
            status=TradeIntentStatus.PASS,
            target_snapshot_id=target_snapshot.snapshot_id,
            target_output_fingerprint=target_snapshot.output_fingerprint,
            portfolio_state_snapshot_id=portfolio_state.snapshot_id,
            portfolio_state_output_fingerprint=portfolio_state.output_fingerprint,
            ai_bridge_status=bridge_result.status,
            delta_count=1,
            total_abs_weight_delta=total_abs_weight_delta,
            gross_buy_weight_delta=gross_buy_weight_delta,
            gross_sell_weight_delta=gross_sell_weight_delta,
            output_fingerprint=output_fingerprint,
            reason_counts=dict(sorted(reason_counts.items())),
            policy={
                "trade_intent": self.policy.model_dump(mode="json"),
                "portfolio_state": self.portfolio_policy.model_dump(mode="json"),
            },
            network_calls=0,
        )
        snapshot = TradeIntentSnapshot(
            snapshot_id=snapshot_id,
            strategy_id=target_snapshot.strategy_id,
            as_of_date=target_snapshot.as_of_date,
            created_at=created_at,
            status=TradeIntentStatus.PASS,
            deltas=[delta],
            lineage=lineage,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        assert_trade_intent_safe(snapshot.model_dump(mode="json"))
        return snapshot

    def _assert_inputs_usable(
        self,
        *,
        target_snapshot: PortfolioTargetSnapshot,
        bridge_result: AIDecisionBridgeResult,
        portfolio_state: PortfolioStateSnapshot,
    ) -> None:
        if self.policy.allow_network_calls:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if target_snapshot.status is not PortfolioTargetStatus.PASS:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
            )
        if target_snapshot.warnings or target_snapshot.errors:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
            )
        if target_snapshot.manifest.network_calls != 0:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if bridge_result.status is not AIDecisionBridgeStatus.PASS or bridge_result.decision is None:
            raise TradeIntentBuildError(TradeIntentReasonCode.AI_BRIDGE_NOT_PASS.value)
        if bridge_result.network_calls != 0:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if portfolio_state.status is not PortfolioStateStatus.PASS:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.PORTFOLIO_STATE_NOT_PASS.value
            )
        if portfolio_state.warnings or portfolio_state.errors:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.PORTFOLIO_STATE_NOT_PASS.value
            )
        if portfolio_state.manifest.network_calls != 0:
            raise TradeIntentBuildError(
                TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if target_snapshot.as_of_date != portfolio_state.as_of_date:
            raise TradeIntentBuildError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
        if target_snapshot.lineage.target_output_fingerprint != target_snapshot.output_fingerprint:
            raise TradeIntentBuildError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
        if bridge_result.decision.lineage != target_snapshot.lineage:
            raise TradeIntentBuildError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
        if bridge_result.decision.strategy_id != target_snapshot.strategy_id:
            raise TradeIntentBuildError(TradeIntentReasonCode.LINEAGE_MISMATCH.value)
        _proposal_for_symbol(target_snapshot, bridge_result.decision.symbol)
        try:
            assert_portfolio_state_compatible_with_target_snapshot(
                state=portfolio_state,
                target=target_snapshot,
                policy=self.portfolio_policy,
            )
            assert_portfolio_state_compatible_with_bridge_result(
                state=portfolio_state,
                bridge_result=bridge_result,
                policy=self.portfolio_policy,
            )
        except PortfolioStateUnusableError as exc:
            raise TradeIntentBuildError(_map_portfolio_error(exc).value) from exc


def _proposal_for_symbol(
    target_snapshot: PortfolioTargetSnapshot,
    symbol: str,
) -> TargetWeightProposal:
    for proposal in target_snapshot.proposals:
        if proposal.symbol == symbol:
            return proposal
    raise TradeIntentBuildError(TradeIntentReasonCode.TARGET_SYMBOL_MISSING.value)


def _base_lineage(
    *,
    target_snapshot: PortfolioTargetSnapshot,
    portfolio_state: PortfolioStateSnapshot,
    snapshot_id: str,
) -> TradeIntentLineage:
    target_lineage = target_snapshot.lineage
    return TradeIntentLineage(
        candidate_packet_id=target_lineage.candidate_packet_id,
        candidate_output_fingerprint=target_lineage.candidate_output_fingerprint,
        universe_snapshot_id=target_lineage.universe_snapshot_id,
        universe_output_fingerprint=target_lineage.universe_output_fingerprint,
        factor_snapshot_id=target_lineage.factor_snapshot_id,
        factor_output_fingerprint=target_lineage.factor_output_fingerprint,
        target_snapshot_id=target_snapshot.snapshot_id,
        target_output_fingerprint=target_snapshot.output_fingerprint,
        portfolio_state_snapshot_id=portfolio_state.snapshot_id,
        portfolio_state_output_fingerprint=portfolio_state.output_fingerprint,
        intent_snapshot_id=snapshot_id,
    )


def _current_weight_for(
    *,
    portfolio_state: PortfolioStateSnapshot,
    symbol: str,
) -> Decimal:
    position = portfolio_state.position_by_symbol.get(symbol)
    if position is None:
        return Decimal("0.0000")
    return _quantize(position.current_weight)


def _current_market_value_for(
    *,
    portfolio_state: PortfolioStateSnapshot,
    symbol: str,
) -> Decimal:
    position = portfolio_state.position_by_symbol.get(symbol)
    if position is None:
        return Decimal("0")
    return position.market_value_krw


def _side_hint(
    *,
    decision: str,
    current_weight: Decimal,
    target_weight: Decimal,
    weight_delta: Decimal,
) -> TradeIntentSideHint:
    if weight_delta == 0:
        return TradeIntentSideHint.HOLD
    if weight_delta > 0:
        return TradeIntentSideHint.BUY
    if target_weight == 0 and current_weight > 0:
        return TradeIntentSideHint.EXIT
    if decision == "SELL":
        return TradeIntentSideHint.SELL
    return TradeIntentSideHint.REDUCE


def _assert_decision_side_matches(*, decision: str, side_hint: TradeIntentSideHint) -> None:
    if side_hint is TradeIntentSideHint.BUY and decision != "BUY":
        raise TradeIntentBuildError(TradeIntentReasonCode.DECISION_SIDE_MISMATCH.value)
    if side_hint is TradeIntentSideHint.HOLD and decision != "HOLD":
        raise TradeIntentBuildError(TradeIntentReasonCode.DECISION_SIDE_MISMATCH.value)
    if side_hint in {
        TradeIntentSideHint.SELL,
        TradeIntentSideHint.REDUCE,
        TradeIntentSideHint.EXIT,
    } and decision not in {"SELL", "REDUCE", "EXIT"}:
        raise TradeIntentBuildError(TradeIntentReasonCode.DECISION_SIDE_MISMATCH.value)


def _cash_hints(
    *,
    side_hint: TradeIntentSideHint,
    weight_delta: Decimal,
    portfolio_state: PortfolioStateSnapshot,
    portfolio_policy: PortfolioStatePolicy,
) -> tuple[Decimal, Decimal]:
    desired_notional = _money(abs(weight_delta) * portfolio_state.cash.total_equity_krw)
    if side_hint is TradeIntentSideHint.HOLD:
        return Decimal("0"), Decimal("0")
    if side_hint is TradeIntentSideHint.BUY:
        min_cash = _money(portfolio_policy.min_cash_weight * portfolio_state.cash.total_equity_krw)
        affordable = max(Decimal("0"), portfolio_state.cash.available_cash_krw - min_cash)
        max_notional = _money(min(desired_notional, affordable))
        return max_notional, -max_notional
    return desired_notional, desired_notional


def _reason_codes_for_side(side_hint: TradeIntentSideHint) -> list[TradeIntentReasonCode]:
    by_side = {
        TradeIntentSideHint.BUY: TradeIntentReasonCode.TARGET_DELTA_BUY,
        TradeIntentSideHint.SELL: TradeIntentReasonCode.TARGET_DELTA_SELL,
        TradeIntentSideHint.REDUCE: TradeIntentReasonCode.TARGET_DELTA_REDUCE,
        TradeIntentSideHint.EXIT: TradeIntentReasonCode.TARGET_DELTA_EXIT,
        TradeIntentSideHint.HOLD: TradeIntentReasonCode.TARGET_DELTA_HOLD,
    }
    return [
        by_side[side_hint],
        TradeIntentReasonCode.TRADE_INTENT_READY,
        TradeIntentReasonCode.CANDIDATE_ORDER_CONTRACT_READY,
    ]


def _map_portfolio_error(exc: PortfolioStateUnusableError) -> TradeIntentReasonCode:
    message = str(exc)
    mapping = {
        PortfolioStateReasonCode.PENDING_CONFLICT.value: TradeIntentReasonCode.PENDING_CONFLICT,
        PortfolioStateReasonCode.CASH_INSUFFICIENT.value: TradeIntentReasonCode.CASH_INSUFFICIENT,
        PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value: TradeIntentReasonCode.EXPOSURE_LIMIT_EXCEEDED,
        PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value: TradeIntentReasonCode.DAILY_USAGE_EXCEEDED,
        PortfolioStateReasonCode.TARGET_SNAPSHOT_NOT_PASS.value: TradeIntentReasonCode.TARGET_SNAPSHOT_NOT_PASS,
        PortfolioStateReasonCode.AI_BRIDGE_NOT_PASS.value: TradeIntentReasonCode.AI_BRIDGE_NOT_PASS,
        PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value: TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO,
        PortfolioStateReasonCode.LINEAGE_MISMATCH.value: TradeIntentReasonCode.LINEAGE_MISMATCH,
    }
    for text, code in mapping.items():
        if text in message:
            return code
    return TradeIntentReasonCode.PORTFOLIO_STATE_NOT_PASS


def _delta(value: Decimal, policy: TradeIntentPolicy) -> Decimal:
    quantized = _quantize(value)
    if abs(quantized) < policy.min_delta_weight:
        return Decimal("0.0000")
    return quantized


def _quantize(value: Decimal) -> Decimal:
    if value == 0:
        return Decimal("0.0000")
    sign = Decimal("-1") if value < 0 else Decimal("1")
    return sign * abs(Decimal(str(value))).quantize(WEIGHT_QUANT, rounding=ROUND_DOWN)


def _money(value: Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_DOWN)


def _output_fingerprint(
    *,
    as_of_date,
    strategy_id: str,
    delta: TradeIntentDelta,
    lineage: TradeIntentLineage,
    policy: TradeIntentPolicy,
    portfolio_policy: PortfolioStatePolicy,
) -> str:
    payload = {
        "schema_version": TRADE_INTENT_SCHEMA_VERSION,
        "strategy_id": strategy_id,
        "as_of_date": as_of_date.isoformat(),
        "delta": _hash_delta(delta),
        "lineage": lineage.model_dump(
            mode="json",
            exclude={"intent_output_fingerprint"},
        ),
        "policy": {
            "trade_intent": policy.model_dump(mode="json"),
            "portfolio_state": portfolio_policy.model_dump(mode="json"),
        },
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _hash_delta(delta: TradeIntentDelta) -> dict[str, Any]:
    payload = delta.model_dump(mode="json")
    payload["lineage"].pop("intent_output_fingerprint", None)
    return payload
