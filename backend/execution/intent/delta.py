"""Trade intent delta computation. No network calls. Fail-closed.

Computes buy/sell quantity deltas by comparing AI Decision target weights
with current portfolio state weights. The portfolio state must carry
lineage from the AI Decision stage.

Fail-closed conditions that produce NO_TRADE:
- Portfolio state status is FAIL
- Any position has negative quantity
- Lineage is broken (missing required fields)
- No target weights provided
- All target weights result in HOLD (below threshold)
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from backend.execution.intent.models import (
    TargetWeightInput,
    TradeIntentDeltaItem,
    TradeIntentDeltaResult,
    TradeIntentDeltaStatus,
    TradeIntentSide,
)
from backend.execution.portfolio.models import (
    PortfolioPosition,
    PortfolioState,
    PortfolioStateLineage,
    PortfolioStateStatus,
)
from backend.logging_utils import get_logger


logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


class TradeIntentDeltaError(RuntimeError):
    """Raised when trade intent delta computation encounters a critical error."""


class TradeIntentDeltaComputer:
    """Computes trade intent deltas from portfolio state and AI Decision target weights.

    No network calls are made. All inputs are in-memory objects.

    Fail-closed: negative positions or broken lineage produces NO_TRADE.
    """

    def __init__(self, min_delta_weight: Decimal = Decimal("0.0001")) -> None:
        self.min_delta_weight = min_delta_weight

    def compute(
        self,
        *,
        portfolio_state: PortfolioState,
        target_weights: list[TargetWeightInput],
        as_of_date: date | None = None,
        now: datetime | None = None,
    ) -> TradeIntentDeltaResult:
        """Compute trade intent deltas.

        Args:
            portfolio_state: Current portfolio state with AI Decision lineage.
            target_weights: Target weights from AI Decision output.
            as_of_date: Optional override for the as-of date.
            now: Optional override for the computation timestamp.

        Returns:
            TradeIntentDeltaResult with status TRADE or NO_TRADE.
        """
        computed_at = (now or datetime.now(KST)).astimezone(KST)
        effective_date = as_of_date or portfolio_state.as_of_date
        lineage = self._build_lineage(portfolio_state)

        # Fail-closed check 1: portfolio state status
        if portfolio_state.status is PortfolioStateStatus.FAIL:
            reason = f"Portfolio state is FAIL: {portfolio_state.errors}"
            logger.warning("Trade intent delta blocked: %s", reason)
            return TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                reason=reason,
                as_of_date=effective_date.isoformat(),
                computed_at=computed_at,
                lineage=lineage,
            )

        # Fail-closed check 2: negative positions
        for position in portfolio_state.positions:
            if position.quantity < 0:
                reason = (
                    f"Negative position detected for {position.symbol}: "
                    f"quantity={position.quantity}"
                )
                logger.error("Trade intent delta blocked: %s", reason)
                return TradeIntentDeltaResult(
                    status=TradeIntentDeltaStatus.NO_TRADE,
                    reason=reason,
                    as_of_date=effective_date.isoformat(),
                    computed_at=computed_at,
                    lineage=lineage,
                )

        # Fail-closed check 3: broken lineage
        lineage_errors = self._validate_lineage(portfolio_state.lineage)
        if lineage_errors:
            reason = f"Broken lineage: {'; '.join(lineage_errors)}"
            logger.error("Trade intent delta blocked: %s", reason)
            return TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                reason=reason,
                as_of_date=effective_date.isoformat(),
                computed_at=computed_at,
                lineage=lineage,
            )

        # Fail-closed check 4: no target weights
        if not target_weights:
            reason = "No target weights provided from AI Decision"
            logger.warning("Trade intent delta blocked: %s", reason)
            return TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                reason=reason,
                as_of_date=effective_date.isoformat(),
                computed_at=computed_at,
                lineage=lineage,
            )

        # Compute deltas for each target weight
        deltas: list[TradeIntentDeltaItem] = []
        total_equity = portfolio_state.cash.total_equity
        position_map = portfolio_state.position_by_symbol

        for target in target_weights:
            delta = self._compute_single_delta(
                target=target,
                position=position_map.get(target.symbol),
                total_equity=total_equity,
            )
            if delta is not None:
                deltas.append(delta)

        if not deltas:
            reason = "All target weights result in HOLD (no actionable deltas)"
            logger.info("Trade intent delta: %s", reason)
            return TradeIntentDeltaResult(
                status=TradeIntentDeltaStatus.NO_TRADE,
                reason=reason,
                as_of_date=effective_date.isoformat(),
                computed_at=computed_at,
                lineage=lineage,
            )

        logger.info("Trade intent delta computed: %d delta(s)", len(deltas))
        return TradeIntentDeltaResult(
            status=TradeIntentDeltaStatus.TRADE,
            deltas=deltas,
            as_of_date=effective_date.isoformat(),
            computed_at=computed_at,
            lineage=lineage,
        )

    def _compute_single_delta(
        self,
        *,
        target: TargetWeightInput,
        position: PortfolioPosition | None,
        total_equity: Decimal,
    ) -> TradeIntentDeltaItem | None:
        """Compute delta for a single ticker.

        Returns None if the delta is below threshold or quantity rounds to zero.
        """
        current_weight = (
            position.current_weight if position is not None else Decimal("0")
        )
        weight_delta = target.target_weight - current_weight

        if abs(weight_delta) < self.min_delta_weight:
            logger.debug(
                "Delta below threshold for %s: delta=%s, threshold=%s",
                target.symbol,
                weight_delta,
                self.min_delta_weight,
            )
            return None

        if weight_delta > 0:
            side = TradeIntentSide.BUY
        else:
            side = TradeIntentSide.SELL

        if side is TradeIntentSide.SELL:
            if position is None:
                logger.warning(
                    "SELL delta computed for %s but no current position held",
                    target.symbol,
                )
                return None

        delta_value = abs(weight_delta) * total_equity
        raw_quantity = int(delta_value / target.current_price)

        if side is TradeIntentSide.SELL and position is not None:
            raw_quantity = min(raw_quantity, position.quantity)

        if raw_quantity <= 0:
            logger.debug(
                "Zero quantity for %s after rounding: delta_value=%s, price=%s",
                target.symbol,
                delta_value,
                target.current_price,
            )
            return None

        notional = Decimal(raw_quantity) * target.current_price

        return TradeIntentDeltaItem(
            symbol=target.symbol,
            side=side,
            quantity=raw_quantity,
            target_weight=target.target_weight,
            current_weight=current_weight,
            weight_delta=weight_delta,
            current_price=target.current_price,
            total_equity=total_equity,
            notional_value=notional,
        )

    @staticmethod
    def _build_lineage(portfolio_state: PortfolioState) -> dict[str, Any]:
        """Build lineage dict from portfolio state for the delta result."""
        lineage = portfolio_state.lineage
        return {
            "ai_decision_id": lineage.ai_decision_id,
            "ai_decision_symbol": lineage.ai_decision_symbol,
            "ai_decision_timestamp": lineage.ai_decision_timestamp.isoformat(),
            "ai_decision_confidence": lineage.ai_decision_confidence,
            "ai_decision_type": lineage.ai_decision_type,
            "source": lineage.source,
            "portfolio_as_of_date": portfolio_state.as_of_date.isoformat(),
        }

    @staticmethod
    def _validate_lineage(lineage: PortfolioStateLineage) -> list[str]:
        """Validate lineage integrity.

        Returns a list of error messages. An empty list means valid lineage.
        """
        errors: list[str] = []
        if not lineage.ai_decision_id:
            errors.append("ai_decision_id is missing")
        if not lineage.ai_decision_symbol:
            errors.append("ai_decision_symbol is missing")
        if not lineage.ai_decision_timestamp:
            errors.append("ai_decision_timestamp is missing")
        if lineage.ai_decision_confidence < 0 or lineage.ai_decision_confidence > 1:
            errors.append("ai_decision_confidence out of range")
        if not lineage.ai_decision_type:
            errors.append("ai_decision_type is missing")
        return errors
