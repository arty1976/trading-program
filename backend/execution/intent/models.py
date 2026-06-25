"""Trade intent delta models for P5H.

These models represent pre-order trade intent deltas computed from
the difference between AI Decision target weights and current portfolio
weights. They contain no executable broker instructions.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


KST = ZoneInfo("Asia/Seoul")


class TradeIntentSide(StrEnum):
    """Side of a trade intent delta."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class TradeIntentDeltaStatus(StrEnum):
    """Status of trade intent delta computation."""

    TRADE = "TRADE"
    NO_TRADE = "NO_TRADE"


class TargetWeightInput(BaseModel):
    """Target weight from AI Decision output for a single ticker.

    This is the input to the delta computer, representing the desired
    portfolio weight for a symbol as determined by the AI Decision stage.
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    target_weight: Decimal = Field(ge=0, le=1)
    decision: str = Field(min_length=1, max_length=20)
    decision_id: str = Field(min_length=1, max_length=100)
    current_price: Decimal = Field(gt=0)


class TradeIntentDeltaItem(BaseModel):
    """Computed trade intent delta for a single ticker.

    Represents the difference between the target weight (from AI Decision)
    and the current weight (from portfolio state), converted to a
    buy/sell quantity at the current market price.
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    side: TradeIntentSide
    quantity: int = Field(ge=0)
    target_weight: Decimal = Field(ge=0, le=1)
    current_weight: Decimal = Field(ge=0, le=1)
    weight_delta: Decimal = Field(ge=Decimal("-1"), le=1)
    current_price: Decimal = Field(ge=0)
    total_equity: Decimal = Field(gt=0)
    notional_value: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def validate_delta(self) -> TradeIntentDeltaItem:
        expected_delta = self.target_weight - self.current_weight
        if abs(expected_delta - self.weight_delta) > Decimal("0.0001"):
            raise ValueError("weight_delta must equal target_weight - current_weight")
        if self.side is TradeIntentSide.BUY and self.weight_delta <= 0:
            raise ValueError("BUY side requires positive weight_delta")
        if self.side is TradeIntentSide.SELL and self.weight_delta >= 0:
            raise ValueError("SELL side requires negative weight_delta")
        if self.side is TradeIntentSide.HOLD and self.weight_delta != 0:
            raise ValueError("HOLD side requires zero weight_delta")
        if self.side is TradeIntentSide.HOLD and self.quantity != 0:
            raise ValueError("HOLD side requires zero quantity")
        if self.side in (TradeIntentSide.BUY, TradeIntentSide.SELL) and self.quantity <= 0:
            raise ValueError(f"{self.side} side requires positive quantity")
        return self


class TradeIntentDeltaResult(BaseModel):
    """Result of trade intent delta computation.

    Status is TRADE when actionable deltas exist, NO_TRADE when fail-closed
    conditions are triggered or all deltas are below threshold.
    """

    model_config = ConfigDict(extra="forbid")

    status: TradeIntentDeltaStatus
    deltas: list[TradeIntentDeltaItem] = Field(default_factory=list)
    reason: str | None = None
    as_of_date: str
    computed_at: datetime
    lineage: dict[str, Any] = Field(default_factory=dict)

    @field_validator("computed_at")
    @classmethod
    def validate_computed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("computed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_result(self) -> TradeIntentDeltaResult:
        if self.status is TradeIntentDeltaStatus.TRADE and not self.deltas:
            raise ValueError("TRADE status requires at least one delta")
        if self.status is TradeIntentDeltaStatus.NO_TRADE and self.deltas:
            raise ValueError("NO_TRADE status cannot contain deltas")
        if self.status is TradeIntentDeltaStatus.NO_TRADE and not self.reason:
            raise ValueError("NO_TRADE status requires a reason")
        return self
