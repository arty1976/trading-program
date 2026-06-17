"""
Risk Guard Module
Enforces pre-trade and portfolio-level risk limits including position weights,
sector/theme concentrations, daily/monthly loss limits, liquidity constraints,
minimum cash ratios, and max open positions.
"""

from typing import Any

from pydantic import BaseModel
from backend.config import get_settings, Settings
from backend.utils.exceptions import RiskLimitExceededError
from backend.logging_utils import get_logger
from backend.risk.risk_policy import RiskPolicy
from backend.risk.risk_result import RiskGuardInput, RiskGuardResult

logger = get_logger(__name__)


class RiskCheckResult(BaseModel):
    passed: bool
    rule_name: str
    message: str | None = None


class RiskGuard:
    def __init__(
        self,
        settings: Settings | None = None,
        policy: RiskPolicy | None = None,
    ):
        self.settings = settings or get_settings()
        self.policy = policy or self._policy_from_settings(self.settings)

    @staticmethod
    def _policy_from_settings(settings: Settings) -> RiskPolicy:
        defaults = RiskPolicy()

        def numeric_setting(name: str, default: float) -> float:
            value = getattr(settings, name, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return default
            return float(value)

        return RiskPolicy(
            max_position_weight=numeric_setting(
                "MAX_POSITION_WEIGHT", defaults.max_position_weight
            ),
            max_single_order_value=numeric_setting(
                "MAX_SINGLE_ORDER_VALUE_KRW", defaults.max_single_order_value
            ),
            max_order_pct_of_avg_trading_value=numeric_setting(
                "MAX_LIQUIDITY_PARTICIPATION_RATE",
                defaults.max_order_pct_of_avg_trading_value,
            ),
            min_cash_ratio_after_order=numeric_setting(
                "MIN_CASH_RATIO", defaults.min_cash_ratio_after_order
            ),
            max_sector_weight=numeric_setting(
                "MAX_SECTOR_WEIGHT", defaults.max_sector_weight
            ),
            max_theme_weight=numeric_setting(
                "MAX_THEME_WEIGHT", defaults.max_theme_weight
            ),
            max_daily_loss_pct=numeric_setting(
                "DAILY_LOSS_LIMIT", defaults.max_daily_loss_pct
            ),
            max_monthly_loss_pct=numeric_setting(
                "MAX_MONTHLY_LOSS", defaults.max_monthly_loss_pct
            ),
            max_drawdown_pct=numeric_setting(
                "MAX_PORTFOLIO_DRAWDOWN", defaults.max_drawdown_pct
            ),
        )

    @staticmethod
    def _field(obj: Any, name: str, default: Any = None) -> Any:
        if obj is None:
            return default
        if isinstance(obj, dict):
            return obj.get(name, default)
        return getattr(obj, name, default)

    @classmethod
    def _float_field(cls, obj: Any, name: str, default: float | None = None) -> float | None:
        value = cls._field(obj, name, default)
        if value is None:
            return default
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _list_field(obj: Any, name: str) -> list[Any]:
        value = RiskGuard._field(obj, name, [])
        return value if isinstance(value, list) else []

    @staticmethod
    def _dict_field(obj: Any, name: str) -> dict[str, Any]:
        value = RiskGuard._field(obj, name, {})
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _pending_order_symbol(order: Any) -> str | None:
        value = RiskGuard._field(order, "symbol")
        return str(value) if value is not None else None

    @staticmethod
    def _event(
        risk_input: RiskGuardInput,
        *,
        event_type: str,
        status: str,
        blocked_stage: str | None,
        reason: str | None,
        warnings: list[str],
    ) -> Any:
        from backend.logging.audit_events import AuditEvent

        return AuditEvent(
            event_type=event_type,
            status=status,
            symbol=risk_input.symbol,
            trading_mode=risk_input.trading_mode,
            blocked_stage=blocked_stage,
            reason=reason,
            warnings=warnings,
            run_id=risk_input.run_id,
            strategy_id=risk_input.strategy_id,
        )

    def evaluate(self, risk_input: RiskGuardInput) -> RiskGuardResult:
        """Evaluate one candidate order and return a structured gate result."""
        candidate = risk_input.candidate_order
        portfolio = risk_input.portfolio_snapshot
        account = risk_input.account_snapshot
        market = risk_input.market_snapshot
        policy = self.policy

        violations: list[str] = []
        reasons: list[str] = []
        warnings: list[str] = []

        candidate_symbol = self._field(candidate, "symbol")
        side = str(self._field(candidate, "side", "BUY")).upper()
        quantity = self._float_field(candidate, "quantity")
        price = self._float_field(candidate, "price")
        order_value = self._float_field(candidate, "order_value")
        if order_value is None and quantity is not None and price is not None:
            order_value = quantity * price

        if candidate_symbol != risk_input.symbol:
            violations.append("SYMBOL_MISMATCH")
            reasons.append("candidate order symbol does not match pipeline symbol")
        if quantity is None or quantity <= 0:
            violations.append("ORDER_QUANTITY_INVALID")
            reasons.append("order quantity must be positive")
        if price is None or price <= 0:
            violations.append("ORDER_PRICE_INVALID")
            reasons.append("order price must be positive")
        if order_value is None or order_value <= 0:
            violations.append("ORDER_VALUE_INVALID")
            reasons.append("order value must be positive")

        if order_value is not None and order_value > policy.max_single_order_value:
            violations.append("SINGLE_ORDER_VALUE_EXCEEDED")
            reasons.append("single order value exceeds policy limit")

        total_equity = self._float_field(portfolio, "total_equity")
        if total_equity is None:
            total_equity = self._float_field(account, "total_equity")
        cash = self._float_field(portfolio, "cash")
        if cash is None:
            cash = self._float_field(account, "cash")
        current_symbol_weight = self._float_field(
            portfolio, "current_symbol_weight", 0.0
        ) or 0.0

        if total_equity is None or total_equity <= 0:
            violations.append("RISK_POLICY_INVALID")
            reasons.append("portfolio total_equity must be positive")
        elif order_value is not None and order_value > 0:
            order_weight = order_value / total_equity
            if current_symbol_weight + order_weight > policy.max_position_weight:
                violations.append("POSITION_WEIGHT_EXCEEDED")
                reasons.append("position weight after order exceeds policy limit")

        if side == "BUY":
            if cash is None or total_equity is None or total_equity <= 0:
                if "RISK_POLICY_INVALID" not in violations:
                    violations.append("RISK_POLICY_INVALID")
                reasons.append("cash and total_equity are required for BUY orders")
            elif order_value is not None:
                cash_ratio_after_order = (cash - order_value) / total_equity
                if cash_ratio_after_order < policy.min_cash_ratio_after_order:
                    violations.append("CASH_RATIO_TOO_LOW")
                    reasons.append("cash ratio after order is below policy minimum")

        avg_trading_value_20d = self._float_field(market, "avg_trading_value_20d")
        if avg_trading_value_20d is None or avg_trading_value_20d <= 0:
            violations.append("ORDER_VALUE_LIQUIDITY_EXCEEDED")
            reasons.append("avg_trading_value_20d must be positive")
        elif order_value is not None:
            max_liquid_order = avg_trading_value_20d * policy.max_order_pct_of_avg_trading_value
            if order_value > max_liquid_order:
                violations.append("ORDER_VALUE_LIQUIDITY_EXCEEDED")
                reasons.append("order value exceeds liquidity participation limit")

        daily_pnl = self._float_field(portfolio, "daily_pnl")
        if daily_pnl is not None and daily_pnl <= policy.max_daily_loss_pct:
            violations.append("DAILY_LOSS_LIMIT_EXCEEDED")
            reasons.append("daily loss limit exceeded")

        monthly_pnl = self._float_field(portfolio, "monthly_pnl")
        if monthly_pnl is not None and monthly_pnl <= policy.max_monthly_loss_pct:
            violations.append("MONTHLY_LOSS_LIMIT_EXCEEDED")
            reasons.append("monthly loss limit exceeded")

        max_drawdown = self._float_field(portfolio, "max_drawdown")
        if max_drawdown is not None and max_drawdown <= policy.max_drawdown_pct:
            violations.append("MAX_DRAWDOWN_EXCEEDED")
            reasons.append("max drawdown limit exceeded")

        pending_orders = self._list_field(portfolio, "pending_orders")
        pending_symbol_count = sum(
            1 for order in pending_orders if self._pending_order_symbol(order) == risk_input.symbol
        )
        if pending_symbol_count >= policy.max_pending_orders_per_symbol:
            violations.append("PENDING_ORDER_EXISTS")
            reasons.append("pending order already exists for symbol")
        if len(pending_orders) >= policy.max_total_pending_orders:
            violations.append("TOO_MANY_PENDING_ORDERS")
            reasons.append("total pending order limit exceeded")

        sector = self._field(candidate, "sector")
        if sector:
            sector_weight = self._dict_field(portfolio, "sector_weights").get(sector)
            if sector_weight is not None:
                sector_weight = float(sector_weight)
                if sector_weight > policy.max_sector_weight:
                    violations.append("SECTOR_WEIGHT_EXCEEDED")
                    reasons.append("sector weight exceeds policy limit")
                elif sector_weight >= policy.max_sector_weight * policy.warn_threshold_ratio:
                    warnings.append("SECTOR_WEIGHT_NEAR_LIMIT")

        theme = self._field(candidate, "theme")
        if theme:
            theme_weight = self._dict_field(portfolio, "theme_weights").get(theme)
            if theme_weight is not None:
                theme_weight = float(theme_weight)
                if theme_weight > policy.max_theme_weight:
                    violations.append("THEME_WEIGHT_EXCEEDED")
                    reasons.append("theme weight exceeds policy limit")
                elif theme_weight >= policy.max_theme_weight * policy.warn_threshold_ratio:
                    warnings.append("THEME_WEIGHT_NEAR_LIMIT")

        spread = self._float_field(market, "bid_ask_spread_pct")
        if spread is not None:
            if spread > policy.max_bid_ask_spread_pct:
                violations.append("BID_ASK_SPREAD_TOO_WIDE")
                reasons.append("bid-ask spread exceeds policy limit")
            elif spread >= policy.max_bid_ask_spread_pct * policy.warn_threshold_ratio:
                warnings.append("BID_ASK_SPREAD_NEAR_LIMIT")

        volatility = self._float_field(market, "volatility_20d")
        if volatility is not None and volatility >= policy.high_volatility_20d:
            warnings.append("VOLATILITY_HIGH")

        market_regime = str(self._field(market, "market_regime", "")).lower()
        if market_regime in {"neutral", "weak_risk_off", "weak risk-off", "risk_off"}:
            warnings.append("MARKET_REGIME_RISK_OFF")
        elif market_regime in {"panic", "halted"}:
            violations.append("MARKET_REGIME_RISK_OFF")
            reasons.append("market regime blocks new orders")

        unique_violations = list(dict.fromkeys(violations))
        unique_warnings = list(dict.fromkeys(warnings))
        risk_score = min(100.0, len(unique_violations) * 25.0 + len(unique_warnings) * 10.0)

        if unique_violations:
            reason = "; ".join(dict.fromkeys(reasons))
            event = self._event(
                risk_input,
                event_type="RISK_GUARD_BLOCKED",
                status="FAIL",
                blocked_stage="RISK_GUARD_BLOCKED",
                reason=reason,
                warnings=unique_warnings,
            )
            return RiskGuardResult.fail_result(
                reason=reason,
                violation_codes=unique_violations,
                warnings=unique_warnings,
                original_order=candidate,
                adjusted_order=None,
                risk_score=risk_score,
                audit_event=event,
            )

        if unique_warnings:
            event = self._event(
                risk_input,
                event_type="RISK_GUARD_WARN",
                status="WARN",
                blocked_stage=None,
                reason="Risk Guard warnings require mode-specific handling",
                warnings=unique_warnings,
            )
            return RiskGuardResult.warn_result(
                warnings=unique_warnings,
                original_order=candidate,
                adjusted_order=candidate,
                risk_score=risk_score,
                audit_event=event,
            )

        event = self._event(
            risk_input,
            event_type="RISK_GUARD_PASS",
            status="PASS",
            blocked_stage=None,
            reason="Risk Guard passed",
            warnings=[],
        )
        return RiskGuardResult.pass_result(
            original_order=candidate,
            adjusted_order=candidate,
            audit_event=event,
        )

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
