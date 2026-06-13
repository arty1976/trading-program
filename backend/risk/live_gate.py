"""
Operator Approval Gate (Live Gate) Module
Enforces manual operator approval for trades when the system is running in `live_approval` mode.
"""

import asyncio
from backend.config import get_settings, Settings
from backend.logging_utils import get_logger
from backend.utils.exceptions import TradingSystemError

logger = get_logger(__name__)


class ApprovalTimeoutError(TradingSystemError):
    """Raised when operator approval times out."""
    pass


class ApprovalRejectedError(TradingSystemError):
    """Raised when operator rejects the trade."""
    pass


class LiveAutoDisabledError(TradingSystemError):
    """Raised when live_auto has not been explicitly enabled by policy."""

    pass


class OperatorApprovalGate:
    def __init__(self, timeout_seconds: float = 300.0, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.timeout_seconds = timeout_seconds
        self.pending_approvals: dict[str, asyncio.Future[bool]] = {}

    async def request_approval(self, order_intent_id: str, order_details: dict) -> None:
        """
        Requests manual approval if in live_approval mode.
        Raises ApprovalTimeoutError or ApprovalRejectedError if not approved.
        Auto-approves for all other modes.
        """
        if self.settings.TRADING_MODE == "live_auto":
            if not self.settings.LIVE_AUTO_ENABLED:
                raise LiveAutoDisabledError(
                    "live_auto is disabled; explicit LIVE_AUTO_ENABLED approval is required"
                )
            return

        if self.settings.TRADING_MODE != "live_approval":
            return

        logger.info(f"🛑 OPERATOR APPROVAL REQUIRED for {order_intent_id}: {order_details}")

        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        self.pending_approvals[order_intent_id] = future

        try:
            approved = await asyncio.wait_for(future, timeout=self.timeout_seconds)
            if not approved:
                raise ApprovalRejectedError(f"Operator rejected order {order_intent_id}")
            logger.info(f"Operator approved order {order_intent_id}")
        except asyncio.TimeoutError:
            raise ApprovalTimeoutError(
                f"Operator approval timed out for {order_intent_id} after {self.timeout_seconds}s"
            )
        finally:
            self.pending_approvals.pop(order_intent_id, None)

    def approve(self, order_intent_id: str) -> None:
        if order_intent_id in self.pending_approvals:
            self.pending_approvals[order_intent_id].set_result(True)

    def reject(self, order_intent_id: str) -> None:
        if order_intent_id in self.pending_approvals:
            self.pending_approvals[order_intent_id].set_result(False)
