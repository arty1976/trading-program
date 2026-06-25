"""Portfolio state models for P5H trade intent delta computation.

These models represent the current portfolio state loaded from fixtures,
carrying lineage from the AI Decision stage. All positions are spot-only
(domestic individual stock cash trades); no derivatives or leverage.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


KST = ZoneInfo("Asia/Seoul")


class PortfolioStateStatus(StrEnum):
    """Portfolio state validation status."""

    PASS = "PASS"
    FAIL = "FAIL"


class PortfolioStateLineage(BaseModel):
    """Lineage carrying provenance from the AI Decision stage.

    The portfolio state must reference the AI decision that produced
    the target weights being compared against. Broken lineage (missing
    required fields) triggers fail-closed NO_TRADE.
    """

    model_config = ConfigDict(extra="forbid")

    ai_decision_id: str = Field(min_length=1, max_length=100)
    ai_decision_symbol: str = Field(pattern=r"^\d{6}$")
    ai_decision_timestamp: datetime
    ai_decision_confidence: float = Field(ge=0.0, le=1.0)
    ai_decision_type: str = Field(min_length=1, max_length=20)
    source: str = Field(default="fixture", min_length=1, max_length=50)

    @field_validator("ai_decision_timestamp")
    @classmethod
    def validate_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("ai_decision_timestamp must be timezone-aware")
        return value.astimezone(KST)


class PortfolioPosition(BaseModel):
    """Current portfolio position for a single ticker (spot only).

    Negative quantities are rejected at validation time (fail-closed).
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    quantity: int = Field(ge=0)
    avg_price: Decimal = Field(ge=0)
    current_price: Decimal = Field(ge=0)
    current_weight: Decimal = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_position(self) -> PortfolioPosition:
        if self.quantity < 0:
            raise ValueError(
                f"Negative position detected for {self.symbol}: "
                f"quantity={self.quantity}"
            )
        if self.quantity > 0 and self.current_price <= 0:
            raise ValueError(
                f"Positive position requires positive current_price for {self.symbol}"
            )
        return self


class PortfolioCash(BaseModel):
    """Cash balance snapshot."""

    model_config = ConfigDict(extra="forbid")

    available_cash: Decimal = Field(ge=0)
    total_equity: Decimal = Field(gt=0)
    cash_weight: Decimal = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_cash(self) -> PortfolioCash:
        if self.available_cash > self.total_equity:
            raise ValueError("available_cash cannot exceed total_equity")
        return self


class PortfolioState(BaseModel):
    """Full portfolio state loaded from fixture with AI Decision lineage.

    The state is read-only and loaded from a fixture file (no network calls).
    It carries lineage from the AI Decision stage to ensure traceability.
    """

    model_config = ConfigDict(extra="forbid")

    as_of_date: date
    state_timestamp: datetime
    status: PortfolioStateStatus = PortfolioStateStatus.PASS
    positions: list[PortfolioPosition] = Field(default_factory=list)
    cash: PortfolioCash
    lineage: PortfolioStateLineage
    errors: list[str] = Field(default_factory=list)

    @field_validator("state_timestamp")
    @classmethod
    def validate_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("state_timestamp must be timezone-aware")
        return value.astimezone(KST)

    @property
    def position_by_symbol(self) -> dict[str, PortfolioPosition]:
        return {pos.symbol: pos for pos in self.positions}

    @model_validator(mode="after")
    def validate_state(self) -> PortfolioState:
        if self.status is PortfolioStateStatus.FAIL and not self.errors:
            raise ValueError("FAIL portfolio state must include errors")
        if self.status is PortfolioStateStatus.PASS and self.errors:
            raise ValueError("PASS portfolio state cannot contain errors")
        symbols = [pos.symbol for pos in self.positions]
        if len(symbols) != len(set(symbols)):
            raise ValueError("Duplicate position symbols detected")
        return self
