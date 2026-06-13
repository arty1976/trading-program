"""
Kill Switch & Circuit Breaker Module
Provides emergency stop capabilities and circuit breakers based on portfolio drawdown
and daily loss limits.
"""

from datetime import datetime
from zoneinfo import ZoneInfo
from backend.config import get_settings, Settings
from backend.logging_utils import get_logger, log_safety_violation
from backend.utils.exceptions import TradingSystemError

logger = get_logger(__name__)


class KillSwitchError(TradingSystemError):
    """Raised when the kill switch is tripped."""
    pass


class KillSwitch:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.is_tripped: bool = False
        self.trip_reason: str | None = None
        self.tripped_at: datetime | None = None

    def trip(self, reason: str) -> None:
        if not self.is_tripped:
            self.is_tripped = True
            self.trip_reason = reason
            self.tripped_at = datetime.now(ZoneInfo("Asia/Seoul"))
            logger.critical(f"🚨 KILL SWITCH TRIPPED: {reason} 🚨")
            log_safety_violation(
                violation_type="KILL_SWITCH_TRIPPED",
                severity="CRITICAL",
                details={"reason": reason}
            )

    def reset(self) -> None:
        if self.is_tripped:
            self.is_tripped = False
            self.trip_reason = None
            self.tripped_at = None
            logger.info("Kill switch has been reset.")

    def check(self) -> None:
        if not self.settings.KILL_SWITCH_ENABLED:
            return
        if self.is_tripped:
            raise KillSwitchError(f"Kill switch is tripped: {self.trip_reason}")

    def evaluate_circuit_breaker(self, daily_pnl_pct: float, max_drawdown: float) -> None:
        """
        Evaluates circuit breaker conditions and trips the kill switch if necessary.
        """
        if daily_pnl_pct <= self.settings.DAILY_LOSS_LIMIT:
            self.trip(f"Daily loss limit breached: {daily_pnl_pct:.4f} <= {self.settings.DAILY_LOSS_LIMIT:.4f}")

        if max_drawdown <= self.settings.MAX_PORTFOLIO_DRAWDOWN:
            self.trip(
                f"Max portfolio drawdown breached: {max_drawdown:.4f} <= {self.settings.MAX_PORTFOLIO_DRAWDOWN:.4f}"
            )
