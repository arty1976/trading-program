"""
Risk Guard Module
Enforces pre-trade and portfolio-level risk limits including position weights,
sector/theme concentrations, daily/monthly loss limits, liquidity constraints,
minimum cash ratios, and max open positions.
"""

from pydantic import BaseModel
from backend.config import get_settings, Settings
from backend.utils.exceptions import RiskLimitExceededError
from backend.logging_utils import get_logger

logger = get_logger(__name__)


class RiskCheckResult(BaseModel):
    passed: bool
    rule_name: str
    message: str | None = None


class RiskGuard:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    def check_stock_weight(self, symbol: str, proposed_weight: float) -> RiskCheckResult:
        max_weight = self.settings.MAX_POSITION_WEIGHT
        if proposed_weight > max_weight:
            msg = f"Stock {symbol} weight {proposed_weight:.4f} exceeds max {max_weight:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="stock_weight", message=msg)
        return RiskCheckResult(passed=True, rule_name="stock_weight")

    def check_sector_theme_weight(
        self, group_type: str, group_name: str, proposed_weight: float
    ) -> RiskCheckResult:
        if group_type.lower() == "sector":
            max_weight = self.settings.MAX_SECTOR_WEIGHT
        elif group_type.lower() == "theme":
            max_weight = self.settings.MAX_THEME_WEIGHT
        else:
            max_weight = min(self.settings.MAX_SECTOR_WEIGHT, self.settings.MAX_THEME_WEIGHT)
            
        if proposed_weight > max_weight:
            msg = f"{group_type.capitalize()} {group_name} weight {proposed_weight:.4f} exceeds max {max_weight:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name=f"{group_type}_weight", message=msg)
        return RiskCheckResult(passed=True, rule_name=f"{group_type}_weight")

    def check_daily_loss(self, daily_pnl_pct: float) -> RiskCheckResult:
        limit = self.settings.DAILY_LOSS_LIMIT
        if daily_pnl_pct <= limit:
            msg = f"Daily loss {daily_pnl_pct:.4f} exceeds limit {limit:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="daily_loss", message=msg)
        return RiskCheckResult(passed=True, rule_name="daily_loss")

    def check_monthly_loss(self, monthly_pnl_pct: float) -> RiskCheckResult:
        limit = self.settings.MAX_MONTHLY_LOSS
        if monthly_pnl_pct <= limit:
            msg = f"Monthly loss {monthly_pnl_pct:.4f} exceeds limit {limit:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="monthly_loss", message=msg)
        return RiskCheckResult(passed=True, rule_name="monthly_loss")

    def check_liquidity(
        self, order_value: float, avg_daily_value_20d: float
    ) -> RiskCheckResult:
        """
        Checks if the order value is within the liquidity limit.
        Max participation rate is typically 0.5% ~ 1.0% of the 20-day average trading value.
        """
        max_participation_rate = self.settings.MAX_LIQUIDITY_PARTICIPATION_RATE
        if avg_daily_value_20d <= 0:
            msg = "Invalid avg_daily_value_20d (<=0)"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="liquidity", message=msg)

        participation = order_value / avg_daily_value_20d
        if participation > max_participation_rate:
            msg = f"Liquidity limit exceeded: participation {participation:.4f} > {max_participation_rate:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="liquidity", message=msg)
        return RiskCheckResult(passed=True, rule_name="liquidity")

    def check_cash_ratio(self, current_cash_ratio: float) -> RiskCheckResult:
        min_cash_ratio = self.settings.MIN_CASH_RATIO
        if current_cash_ratio < min_cash_ratio:
            msg = f"Cash ratio {current_cash_ratio:.4f} below minimum {min_cash_ratio:.4f}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="cash_ratio", message=msg)
        return RiskCheckResult(passed=True, rule_name="cash_ratio")

    def check_open_positions(self, current_open_positions: int) -> RiskCheckResult:
        max_open = self.settings.MAX_OPEN_POSITIONS
        if current_open_positions >= max_open:
            msg = f"Open positions {current_open_positions} reaches or exceeds max {max_open}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="open_positions", message=msg)
        return RiskCheckResult(passed=True, rule_name="open_positions")

    def check_order_value(self, order_value: float) -> RiskCheckResult:
        max_value = self.settings.MAX_SINGLE_ORDER_VALUE_KRW
        if order_value <= 0 or order_value > max_value:
            msg = f"Order value {order_value:.0f} is outside the allowed range (0, {max_value:.0f}]"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="order_value", message=msg)
        return RiskCheckResult(passed=True, rule_name="order_value")

    def check_daily_trade_count(self, current_daily_trades: int) -> RiskCheckResult:
        max_trades = self.settings.MAX_DAILY_TRADES
        if current_daily_trades >= max_trades:
            msg = f"Daily trade count {current_daily_trades} reaches or exceeds max {max_trades}"
            logger.warning(msg)
            return RiskCheckResult(passed=False, rule_name="daily_trade_count", message=msg)
        return RiskCheckResult(passed=True, rule_name="daily_trade_count")

    def validate_pre_trade(
        self,
        symbol: str,
        proposed_stock_weight: float,
        sector_name: str | None,
        proposed_sector_weight: float | None,
        theme_name: str | None,
        proposed_theme_weight: float | None,
        daily_pnl_pct: float,
        monthly_pnl_pct: float,
        order_value: float,
        avg_daily_value_20d: float,
        current_cash_ratio: float,
        current_open_positions: int = 0,
        current_daily_trades: int = 0,
    ) -> None:
        """
        Runs all pre-trade risk checks. Raises RiskLimitExceededError on first failure.
        """
        checks = [
            self.check_stock_weight(symbol, proposed_stock_weight),
            self.check_daily_loss(daily_pnl_pct),
            self.check_monthly_loss(monthly_pnl_pct),
            self.check_liquidity(order_value, avg_daily_value_20d),
            self.check_order_value(order_value),
            self.check_cash_ratio(current_cash_ratio),
            self.check_open_positions(current_open_positions),
            self.check_daily_trade_count(current_daily_trades),
        ]

        if sector_name and proposed_sector_weight is not None:
            checks.append(self.check_sector_theme_weight("sector", sector_name, proposed_sector_weight))

        if theme_name and proposed_theme_weight is not None:
            checks.append(self.check_sector_theme_weight("theme", theme_name, proposed_theme_weight))

        for result in checks:
            if not result.passed:
                raise RiskLimitExceededError(result.message or f"Risk check failed: {result.rule_name}")

        logger.info(f"Pre-trade risk validation passed for {symbol}")
