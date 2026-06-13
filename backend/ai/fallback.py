"""
Fallback Rule Engine for K-Stock Quant Auto-Trading System.

This module provides a deterministic, rule-based fallback mechanism that is
activated when the primary AI decision provider (OpenRouter/Qwen) is unavailable,
times out, or returns invalid responses. 

Safety Principles:
- Restricts all new BUY orders to prevent unvalidated market entries.
- Allows only rule-based liquidations (SELL) or risk-reduction trades for existing positions.
- Allows CANCEL orders to clean up pending/unfilled orders.
- Defaults to NO_TRADE for HOLD or unspecified actions.
"""

from enum import Enum
from typing import Any
from datetime import datetime
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, ConfigDict

from backend.logging_utils import get_logger

logger = get_logger(__name__)

KST = ZoneInfo("Asia/Seoul")


class TradeAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    CANCEL = "CANCEL"
    NO_TRADE = "NO_TRADE"


class FallbackInput(BaseModel):
    """Input payload for the fallback rule engine."""
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(..., min_length=1, max_length=10)
    current_position_qty: int = Field(default=0, ge=0)
    proposed_action: TradeAction | None = None
    is_risk_reduction: bool = False
    timestamp: datetime = Field(default_factory=lambda: datetime.now(KST))

    @field_validator("timestamp", mode="before")
    @classmethod
    def ensure_timezone_aware(cls, v: Any) -> datetime:
        if isinstance(v, str):
            dt = datetime.fromisoformat(v)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            return dt
        if isinstance(v, datetime) and v.tzinfo is None:
            return v.replace(tzinfo=KST)
        return v


class FallbackDecision(BaseModel):
    """Output decision from the fallback rule engine."""
    model_config = ConfigDict(extra="forbid")

    symbol: str
    action: TradeAction
    allowed: bool
    reason: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(KST))


class FallbackRuleEngine:
    """
    Evaluates trade proposals under fallback conditions (AI unavailable).
    Enforces strict safety rules: no new buys, only liquidations or risk-reduction sells.
    """

    def evaluate(self, input_data: FallbackInput | dict[str, Any]) -> FallbackDecision:
        if isinstance(input_data, dict):
            input_data = FallbackInput(**input_data)
            
        logger.info(
            f"Evaluating fallback decision for symbol={input_data.symbol}, "
            f"proposed={input_data.proposed_action}, position_qty={input_data.current_position_qty}"
        )

        # 1. Restrict all new BUY orders
        if input_data.proposed_action == TradeAction.BUY:
            reason = "Fallback mode active: New BUY orders are strictly restricted."
            logger.warning(f"Fallback restriction: {reason} (symbol={input_data.symbol})")
            return FallbackDecision(
                symbol=input_data.symbol,
                action=TradeAction.NO_TRADE,
                allowed=False,
                reason=reason,
                timestamp=input_data.timestamp,
            )

        # 2. Allow SELL orders only for liquidation or risk-reduction of existing positions
        if input_data.proposed_action == TradeAction.SELL:
            if input_data.current_position_qty <= 0:
                reason = "Fallback mode: SELL rejected, no existing position to liquidate."
                logger.warning(f"Fallback restriction: {reason} (symbol={input_data.symbol})")
                return FallbackDecision(
                    symbol=input_data.symbol,
                    action=TradeAction.NO_TRADE,
                    allowed=False,
                    reason=reason,
                    timestamp=input_data.timestamp,
                )
            
            if input_data.is_risk_reduction:
                reason = "Fallback mode: Risk-reduction SELL allowed for existing position."
            else:
                reason = "Fallback mode: Liquidation SELL allowed for existing position."
                
            logger.info(f"Fallback approval: {reason} (symbol={input_data.symbol})")
            return FallbackDecision(
                symbol=input_data.symbol,
                action=TradeAction.SELL,
                allowed=True,
                reason=reason,
                timestamp=input_data.timestamp,
            )

        # 3. Allow CANCEL orders (risk reduction / cleanup)
        if input_data.proposed_action == TradeAction.CANCEL:
            reason = "Fallback mode: CANCEL allowed for order cleanup."
            logger.info(f"Fallback approval: {reason} (symbol={input_data.symbol})")
            return FallbackDecision(
                symbol=input_data.symbol,
                action=TradeAction.CANCEL,
                allowed=True,
                reason=reason,
                timestamp=input_data.timestamp,
            )

        # 4. Default to NO_TRADE for None or HOLD actions
        reason = "Fallback mode: No actionable trade proposed or HOLD requested, defaulting to NO_TRADE."
        logger.info(f"Fallback default: {reason} (symbol={input_data.symbol})")
        return FallbackDecision(
            symbol=input_data.symbol,
            action=TradeAction.NO_TRADE,
            allowed=True,
            reason=reason,
            timestamp=input_data.timestamp,
        )


# Singleton instance for easy importing
fallback_engine = FallbackRuleEngine()
