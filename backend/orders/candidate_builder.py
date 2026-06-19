"""CandidateOrderBuilder: transforms a validated AI decision into an OrderIntent.

Combines:
  validated_decision (AIDecisionPayload)
  + portfolio_snapshot (cash, positions, weights)
  + market_data (close_price as proxy for current price)
  + settings (limits)
→ OrderIntent | CandidateOrderResult(BLOCKED)
"""

from __future__ import annotations

import math
from typing import Any

from backend.ai.validator import AIDecisionPayload
from backend.config import Settings, get_settings
from backend.orders.order_intent import CandidateOrderResult, OrderIntent
from backend.orders.tick_size import round_to_tick
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

# Modes that accept close_price as price proxy
_OFFLINE_MODES = {
    TradingMode.DRY_RUN,
    TradingMode.PAPER_TRADING,
    TradingMode.KIS_VIRTUAL,
}


class CandidateOrderBuilder:
    """Builds an OrderIntent from a validated AI decision and context."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build(
        self,
        context: TradingPipelineContext,
        validated_decision: AIDecisionPayload | dict[str, Any],
    ) -> CandidateOrderResult:
        """Build a candidate order.

        Returns ``CandidateOrderResult`` with ``status="PASS"`` and a
        populated ``order_intent``, or ``status="BLOCKED"`` with
        ``reason`` and ``violation_codes`` explaining why.
        """
        # Normalise decision to AIDecisionPayload if dict
        if isinstance(validated_decision, dict):
            decision = AIDecisionPayload(**validated_decision)
        else:
            decision = validated_decision

        # HOLD → no order (pipeline already blocks HOLD before this stage,
        # but we guard defensively)
        if decision.decision == "HOLD":
            return CandidateOrderResult(
                status="BLOCKED",
                reason="HOLD decision does not generate an order",
                violation_codes=["HOLD_NO_ORDER"],
            )

        # RI-3: live modes require a real-time price source
        if context.trading_mode not in _OFFLINE_MODES:
            return CandidateOrderResult(
                status="BLOCKED",
                reason=(
                    f"Trading mode {context.trading_mode} requires a real-time "
                    "price source; close_price alone is not permitted"
                ),
                violation_codes=["LIVE_PRICE_SOURCE_MISSING"],
            )

        # Extract price from market_data
        price_raw = self._extract_price(context)
        if price_raw is None or price_raw <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason="No valid price available in market_data",
                violation_codes=["PRICE_UNAVAILABLE"],
            )

        # Dispatch by decision type
        if decision.decision == "BUY":
            return self._build_buy(context, decision, price_raw)
        elif decision.decision in ("SELL", "REDUCE"):
            return self._build_sell_reduce(context, decision, price_raw)
        elif decision.decision == "EXIT":
            return self._build_exit(context, decision, price_raw)
        else:
            return CandidateOrderResult(
                status="BLOCKED",
                reason=f"Unsupported decision type: {decision.decision}",
                violation_codes=["UNSUPPORTED_DECISION"],
            )

    # ------------------------------------------------------------------
    # BUY
    # ------------------------------------------------------------------

    def _build_buy(
        self,
        context: TradingPipelineContext,
        decision: AIDecisionPayload,
        price_raw: float,
    ) -> CandidateOrderResult:
        warnings: list[str] = []
        portfolio = context.portfolio_snapshot
        total_equity = float(portfolio.get("total_equity", 0))
        cash = float(portfolio.get("cash", 0))

        if cash <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason="Insufficient cash for BUY",
                violation_codes=["INSUFFICIENT_CASH"],
            )

        # Target buy value (before any cap)
        buy_value = decision.target_weight * total_equity

        # Apply caps
        caps: list[tuple[float, str]] = [
            (float(decision.max_order_value), "MAX_ORDER_VALUE_CAPPED"),
            (float(self._settings.MAX_SINGLE_ORDER_VALUE_KRW), "MAX_SINGLE_ORDER_VALUE_CAPPED"),
            (cash, "CASH_LIMIT_CAPPED"),
        ]

        # Liquidity cap
        avg_trading_value = float(
            context.market_snapshot.get("avg_trading_value_20d", 0)
        )
        if avg_trading_value > 0:
            liquidity_cap = avg_trading_value * self._settings.MAX_LIQUIDITY_PARTICIPATION_RATE
            caps.append((liquidity_cap, "LIQUIDITY_LIMIT_CAPPED"))

        for cap_value, cap_warning in caps:
            if cap_value > 0 and buy_value > cap_value:
                buy_value = cap_value
                warnings.append(cap_warning)

        # Round price to tick (BUY rounds up)
        price = round_to_tick(price_raw, "BUY")

        # Calculate quantity
        quantity = int(buy_value // price)

        # RI-4: Re-verify notional after tick rounding
        quantity, post_warnings = self._enforce_notional_limits_buy(
            quantity, price, decision, cash, avg_trading_value,
        )
        warnings.extend(post_warnings)

        if quantity <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason="BUY quantity is zero after applying all limits",
                violation_codes=["BUY_QUANTITY_ZERO"],
                warnings=warnings,
            )

        notional = quantity * price
        return CandidateOrderResult(
            status="PASS",
            order_intent=OrderIntent(
                symbol=decision.symbol,
                side="BUY",
                decision="BUY",
                quantity=quantity,
                price=price,
                notional_value=notional,
                order_value=notional,
                target_weight=decision.target_weight,
                max_order_value=decision.max_order_value,
                order_reason="BUY: target_weight allocation",
                run_id=context.run_id,
                strategy_id=context.strategy_id,
                warnings=warnings,
            ),
            warnings=warnings,
        )

    def _enforce_notional_limits_buy(
        self,
        quantity: int,
        price: int,
        decision: AIDecisionPayload,
        cash: float,
        avg_trading_value: float,
    ) -> tuple[int, list[str]]:
        """Reduce quantity until notional satisfies all hard limits.

        This is necessary because tick rounding may push the notional
        above the caps that were applied to ``buy_value``.
        """
        warnings: list[str] = []
        limits: list[tuple[float, str]] = [
            (float(decision.max_order_value), "POST_TICK_MAX_ORDER_VALUE_REDUCED"),
            (float(self._settings.MAX_SINGLE_ORDER_VALUE_KRW), "POST_TICK_MAX_SINGLE_ORDER_REDUCED"),
            (cash, "POST_TICK_CASH_REDUCED"),
        ]
        if avg_trading_value > 0:
            liq = avg_trading_value * self._settings.MAX_LIQUIDITY_PARTICIPATION_RATE
            limits.append((liq, "POST_TICK_LIQUIDITY_REDUCED"))

        for limit, warning_code in limits:
            if limit > 0 and quantity * price > limit:
                quantity = int(limit // price)
                warnings.append(warning_code)

        return quantity, warnings

    # ------------------------------------------------------------------
    # SELL / REDUCE
    # ------------------------------------------------------------------

    def _build_sell_reduce(
        self,
        context: TradingPipelineContext,
        decision: AIDecisionPayload,
        price_raw: float,
    ) -> CandidateOrderResult:
        warnings: list[str] = []
        portfolio = context.portfolio_snapshot
        total_equity = float(portfolio.get("total_equity", 0))

        # Get current position
        current_qty = self._current_position_qty(context)
        if current_qty <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason=f"{decision.decision} requires existing position but none found",
                violation_codes=[f"{decision.decision}_NO_POSITION"],
            )

        # RI-5: Check that target_weight < current_weight
        current_weight = self._current_weight(context)
        if decision.target_weight >= current_weight:
            return CandidateOrderResult(
                status="BLOCKED",
                reason=(
                    f"{decision.decision} target_weight ({decision.target_weight:.4f}) "
                    f"is not below current_weight ({current_weight:.4f})"
                ),
                violation_codes=["TARGET_WEIGHT_NOT_BELOW_CURRENT"],
            )

        # Weight reduction → quantity
        excess_weight = current_weight - decision.target_weight
        if total_equity > 0 and price_raw > 0:
            sell_value = excess_weight * total_equity
            price = round_to_tick(price_raw, "SELL")
            sell_qty = min(int(math.floor(sell_value / price)), current_qty)
        else:
            sell_qty = 0
            price = round_to_tick(price_raw, "SELL") if price_raw > 0 else 0

        if sell_qty <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason=f"{decision.decision} sell quantity is zero",
                violation_codes=["SELL_QUANTITY_ZERO"],
            )

        notional = sell_qty * price
        return CandidateOrderResult(
            status="PASS",
            order_intent=OrderIntent(
                symbol=decision.symbol,
                side="SELL",
                decision=decision.decision,
                quantity=sell_qty,
                price=price,
                notional_value=notional,
                order_value=notional,
                target_weight=decision.target_weight,
                max_order_value=decision.max_order_value,
                order_reason=f"{decision.decision}: weight reduction from {current_weight:.4f} to {decision.target_weight:.4f}",
                run_id=context.run_id,
                strategy_id=context.strategy_id,
                warnings=warnings,
            ),
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    # EXIT
    # ------------------------------------------------------------------

    def _build_exit(
        self,
        context: TradingPipelineContext,
        decision: AIDecisionPayload,
        price_raw: float,
    ) -> CandidateOrderResult:
        current_qty = self._current_position_qty(context)
        if current_qty <= 0:
            return CandidateOrderResult(
                status="BLOCKED",
                reason="EXIT requires existing position but none found",
                violation_codes=["EXIT_NO_POSITION"],
            )

        price = round_to_tick(price_raw, "SELL")
        notional = current_qty * price
        return CandidateOrderResult(
            status="PASS",
            order_intent=OrderIntent(
                symbol=decision.symbol,
                side="SELL",
                decision="EXIT",
                quantity=current_qty,
                price=price,
                notional_value=notional,
                order_value=notional,
                target_weight=decision.target_weight,
                max_order_value=decision.max_order_value,
                order_reason="EXIT: full position liquidation",
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            ),
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_price(context: TradingPipelineContext) -> float | None:
        md = context.market_data
        if md is None:
            return None
        if isinstance(md, dict):
            return md.get("close_price")
        return getattr(md, "close_price", None)

    @staticmethod
    def _current_position_qty(context: TradingPipelineContext) -> int:
        positions = context.portfolio_snapshot.get("current_positions", {})
        pos = positions.get(context.symbol, {})
        return int(pos.get("quantity", 0))

    @staticmethod
    def _current_weight(context: TradingPipelineContext) -> float:
        return float(
            context.portfolio_snapshot.get("current_symbol_weight", 0.0)
        )


def create_candidate_order_fn(
    builder: CandidateOrderBuilder,
):
    """Create a pipeline-compatible ``candidate_order_fn`` from a builder.

    The returned async function matches the existing pipeline callback
    signature ``(context, canonical_decision) -> dict | None``.  Internally
    it uses ``CandidateOrderResult`` to preserve audit information.
    """
    from backend.orders.order_events import record_candidate_order_event

    async def _candidate_order_fn(
        context: TradingPipelineContext,
        canonical_decision: dict[str, Any] | AIDecisionPayload,
    ) -> dict[str, Any] | None:
        result = builder.build(context, canonical_decision)

        if result.status == "BLOCKED":
            await record_candidate_order_event(
                context,
                event_type="CANDIDATE_ORDER_BLOCKED",
                status="BLOCKED",
                reason=result.reason or "Candidate order blocked",
                warnings=result.warnings,
                blocked_stage="CANDIDATE_ORDER_BLOCKED",
            )
            return None

        assert result.order_intent is not None
        intent = result.order_intent

        # Record adjustment warnings if any
        event_type = "CANDIDATE_ORDER_CREATED"
        if intent.warnings:
            event_type = "CANDIDATE_ORDER_ADJUSTED"

        await record_candidate_order_event(
            context,
            event_type=event_type,
            status="PASS",
            reason=intent.order_reason,
            warnings=intent.warnings,
        )

        return intent.to_candidate_order_dict()

    return _candidate_order_fn
