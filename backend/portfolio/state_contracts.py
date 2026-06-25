"""Fail-closed P5G portfolio-state gates for P5E/P5F outputs."""

from __future__ import annotations

from decimal import Decimal

from backend.ai.decision_bridge_models import (
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
)
from backend.portfolio.models import (
    PortfolioStatePolicy,
    PortfolioStateReasonCode,
    PortfolioStateSnapshot,
    PortfolioStateStatus,
)
from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    PortfolioTargetStatus,
    TargetWeightProposal,
)


class PortfolioStateUnusableError(RuntimeError):
    """Raised when portfolio state or downstream target conflicts fail closed."""


def assert_portfolio_state_usable(
    snapshot: PortfolioStateSnapshot,
    *,
    policy: PortfolioStatePolicy | None = None,
) -> None:
    policy = policy or PortfolioStatePolicy()
    if snapshot.status is not PortfolioStateStatus.PASS:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.STATE_INPUT_MISSING.value
        )
    if snapshot.errors or snapshot.warnings:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.STATE_INPUT_MISSING.value
        )
    if snapshot.manifest.network_calls != 0 or policy.allow_network_calls:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value
        )
    if snapshot.cash.cash_weight < policy.min_cash_weight:
        raise PortfolioStateUnusableError(PortfolioStateReasonCode.CASH_INSUFFICIENT.value)
    if snapshot.daily_usage.used_order_count > snapshot.daily_usage.max_order_count:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
        )
    for weight in snapshot.exposures.sector_weights.values():
        if weight > policy.max_sector_weight:
            raise PortfolioStateUnusableError(
                PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
            )
    for weight in snapshot.exposures.theme_weights.values():
        if weight > policy.max_theme_weight:
            raise PortfolioStateUnusableError(
                PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
            )


def assert_portfolio_state_compatible_with_target_snapshot(
    *,
    state: PortfolioStateSnapshot,
    target: PortfolioTargetSnapshot,
    policy: PortfolioStatePolicy | None = None,
) -> None:
    policy = policy or PortfolioStatePolicy()
    assert_portfolio_state_usable(state, policy=policy)
    if target.status is not PortfolioTargetStatus.PASS:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.TARGET_SNAPSHOT_NOT_PASS.value
        )
    if target.as_of_date != state.as_of_date:
        raise PortfolioStateUnusableError(PortfolioStateReasonCode.LINEAGE_MISMATCH.value)
    if target.manifest.network_calls != 0:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value
        )
    _assert_target_proposals_compatible(
        state=state,
        proposals=target.proposals,
        policy=policy,
    )


def assert_portfolio_state_compatible_with_bridge_result(
    *,
    state: PortfolioStateSnapshot,
    bridge_result: AIDecisionBridgeResult,
    policy: PortfolioStatePolicy | None = None,
) -> None:
    policy = policy or PortfolioStatePolicy()
    assert_portfolio_state_usable(state, policy=policy)
    if bridge_result.status is not AIDecisionBridgeStatus.PASS or bridge_result.decision is None:
        raise PortfolioStateUnusableError(PortfolioStateReasonCode.AI_BRIDGE_NOT_PASS.value)
    if bridge_result.network_calls != 0:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value
        )
    symbol = bridge_result.decision.symbol
    if symbol in state.pending_symbols:
        raise PortfolioStateUnusableError(PortfolioStateReasonCode.PENDING_CONFLICT.value)
    current_weight = state.position_by_symbol.get(symbol).current_weight if symbol in state.position_by_symbol else Decimal("0")
    buy_delta = max(Decimal("0"), bridge_result.decision.target_weight - current_weight)
    _assert_cash_available_for_buy_delta(state=state, buy_delta=buy_delta, policy=policy)
    position = state.position_by_symbol.get(symbol)
    if position is not None:
        _assert_projected_exposure(
            state=state,
            sector=position.sector,
            theme=position.theme,
            current_weight=current_weight,
            target_weight=bridge_result.decision.target_weight,
            policy=policy,
        )


def _assert_target_proposals_compatible(
    *,
    state: PortfolioStateSnapshot,
    proposals: list[TargetWeightProposal],
    policy: PortfolioStatePolicy,
) -> None:
    total_buy_delta = Decimal("0")
    for proposal in proposals:
        if proposal.symbol in state.pending_symbols:
            raise PortfolioStateUnusableError(PortfolioStateReasonCode.PENDING_CONFLICT.value)
        current_position = state.position_by_symbol.get(proposal.symbol)
        current_weight = (
            current_position.current_weight if current_position is not None else Decimal("0")
        )
        total_buy_delta += max(Decimal("0"), proposal.target_weight - current_weight)
        _assert_projected_exposure(
            state=state,
            sector=proposal.sector,
            theme=proposal.theme,
            current_weight=current_weight,
            target_weight=proposal.target_weight,
            policy=policy,
        )
    _assert_cash_available_for_buy_delta(
        state=state,
        buy_delta=total_buy_delta,
        policy=policy,
    )
    if total_buy_delta > 0 and state.daily_usage.used_order_count >= state.daily_usage.max_order_count:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
        )
    if state.daily_usage.used_gross_buy_weight + total_buy_delta > state.daily_usage.max_gross_buy_weight:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
        )


def _assert_cash_available_for_buy_delta(
    *,
    state: PortfolioStateSnapshot,
    buy_delta: Decimal,
    policy: PortfolioStatePolicy,
) -> None:
    required_cash_krw = buy_delta * state.cash.total_equity_krw
    min_cash_krw = policy.min_cash_weight * state.cash.total_equity_krw
    if state.cash.available_cash_krw - required_cash_krw < min_cash_krw:
        raise PortfolioStateUnusableError(PortfolioStateReasonCode.CASH_INSUFFICIENT.value)


def _assert_projected_exposure(
    *,
    state: PortfolioStateSnapshot,
    sector: str,
    theme: str,
    current_weight: Decimal,
    target_weight: Decimal,
    policy: PortfolioStatePolicy,
) -> None:
    sector_key = sector.strip().upper() or "UNCLASSIFIED"
    theme_key = theme.strip().upper() or "UNCLASSIFIED"
    projected_sector = (
        state.exposures.sector_weights.get(sector_key, Decimal("0"))
        - current_weight
        + target_weight
    )
    projected_theme = (
        state.exposures.theme_weights.get(theme_key, Decimal("0"))
        - current_weight
        + target_weight
    )
    if projected_sector > policy.max_sector_weight:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
        )
    if projected_theme > policy.max_theme_weight:
        raise PortfolioStateUnusableError(
            PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
        )
