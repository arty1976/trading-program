"""
Kill Switch & Circuit Breaker Module
Provides emergency stop capabilities and circuit breakers based on portfolio drawdown
and daily loss limits.
"""

from datetime import datetime
from zoneinfo import ZoneInfo
from backend.config import get_settings, Settings
from backend.logging_utils import get_logger, log_safety_violation
from backend.security.masking import mask_string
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
        reason = mask_string(reason)
        if not self.is_tripped:
            self.is_tripped = True
            self.trip_reason = reason
            self.tripped_at = datetime.now(ZoneInfo("Asia/Seoul"))
            logger.critical(f"KILL SWITCH TRIPPED: {reason}")
            log_safety_violation(
                violation_type="KILL_SWITCH_TRIPPED",
                severity="CRITICAL",
                details={"reason": reason}
            )

    def reset(self, *, operator_name: str, reason: str) -> None:
        operator_name = operator_name.strip()
        reason = reason.strip()
        if not operator_name or len(operator_name) > 50:
            raise ValueError("operator_name is required and must be at most 50 characters")
        if not reason or len(reason) > 255:
            raise ValueError("reason is required and must be at most 255 characters")
        reason = mask_string(reason)
        if self.is_tripped:
            previous_reason = self.trip_reason
            self.is_tripped = False
            self.trip_reason = None
            self.tripped_at = None
            logger.warning("Kill switch reset by authorized operator.")
            log_safety_violation(
                violation_type="KILL_SWITCH_RESET",
                severity="WARNING",
                details={
                    "operator_name": operator_name,
                    "reason": reason,
                    "previous_trip_reason": previous_reason,
                },
            )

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
