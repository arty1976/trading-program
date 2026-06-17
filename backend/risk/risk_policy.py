"""Risk Guard policy values used by the trading pipeline gate."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class RiskPolicy(BaseModel):
    max_position_weight: float = Field(default=0.15, gt=0.0, le=1.0)
    max_single_order_value: float = Field(default=2_000_000.0, gt=0.0)
    max_order_pct_of_avg_trading_value: float = Field(default=0.01, gt=0.0, le=1.0)
    min_cash_ratio_after_order: float = Field(default=0.10, ge=0.0, le=1.0)
    max_sector_weight: float = Field(default=0.30, gt=0.0, le=1.0)
    max_theme_weight: float = Field(default=0.30, gt=0.0, le=1.0)
    max_daily_loss_pct: float = Field(default=-0.03, ge=-1.0, le=0.0)
    max_monthly_loss_pct: float = Field(default=-0.08, ge=-1.0, le=0.0)
    max_drawdown_pct: float = Field(default=-0.15, ge=-1.0, le=0.0)
    max_pending_orders_per_symbol: int = Field(default=1, ge=0)
    max_total_pending_orders: int = Field(default=10, ge=0)
    max_bid_ask_spread_pct: float = Field(default=0.02, gt=0.0, le=1.0)
    warn_threshold_ratio: float = Field(default=0.90, gt=0.0, le=1.0)
    high_volatility_20d: float = Field(default=0.05, gt=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_pending_order_limits(self) -> "RiskPolicy":
        if self.max_pending_orders_per_symbol > self.max_total_pending_orders:
            raise ValueError(
                "max_pending_orders_per_symbol cannot exceed max_total_pending_orders"
            )
        return self
