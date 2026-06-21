"""
Execution Reconciler
Periodically compares internal positions and order state with the broker KIS API account status.
Halts new orders if a mismatch is found (fail-closed).
"""

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any, Protocol
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.logging_utils import get_logger, log_safety_violation
from backend.db.session import get_session
from backend.db.models import Position, Order
from backend.execution.order_state_machine import OrderStatus
from backend.execution.reconciliation_evidence import (
    ReconciliationCheckpointStatus,
    complete_reconciliation_checkpoint,
    is_authoritative_live_auto_reconciliation,
    start_reconciliation_checkpoint,
)
from backend.utils.exceptions import APIConnectionError, OrderExecutionError

logger = get_logger(__name__)


class ReconciliationHaltedError(OrderExecutionError):
    """Raised when trading is halted due to reconciliation mismatch or failure."""
    pass


class BrokerAdapterProtocol(Protocol):
    """Protocol for broker adapters (e.g., KIS Virtual/Real)."""
    async def get_positions(self) -> list[dict[str, Any]]: ...
    async def get_open_orders(self) -> list[dict[str, Any]]: ...


class BrokerPosition(BaseModel):
    symbol: str
    quantity: int
    avg_price: float


class BrokerOrderState(BaseModel):
    client_order_id: str
    status: str
    executed_quantity: int


class ReconciliationResult(BaseModel):
    is_matched: bool
    mismatched_symbols: list[str] = Field(default_factory=list)
    mismatched_orders: list[str] = Field(default_factory=list)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(ZoneInfo("Asia/Seoul")))
    message: str = ""


class ExecutionReconciler:
    """
    Compares internal positions and order states with the broker KIS API account status.
    Halts new orders if a mismatch is found (fail-closed).
    """
    
    def __init__(self, broker_adapter: BrokerAdapterProtocol | None = None):
        self.broker_adapter = broker_adapter
        self._halt_trading = broker_adapter is None
        self._last_result: ReconciliationResult | None = None

    @property
    def is_halted(self) -> bool:
        """Returns True if trading is halted due to reconciliation mismatch or error."""
        return self._halt_trading

    def ensure_trading_allowed(self) -> None:
        """
        Checks if trading is allowed. Raises ReconciliationHaltedError if halted.
        This should be called by the OMS before submitting any new order.
        """
        if self._halt_trading:
            raise ReconciliationHaltedError(
                "Trading is halted due to reconciliation mismatch or previous failure. "
                "Manual intervention or successful reconciliation required."
            )

    async def fetch_broker_positions(self) -> list[BrokerPosition]:
        """Fetch positions from the broker adapter."""
        if not self.broker_adapter:
            raise APIConnectionError("No broker adapter configured for reconciliation")
        
        try:
            raw_positions = await self.broker_adapter.get_positions()
            return [BrokerPosition(**p) for p in raw_positions]
        except Exception as e:
            logger.error(f"Failed to fetch broker positions: {e}")
            raise APIConnectionError(f"Broker position fetch failed: {e}") from e

    async def fetch_broker_orders(self) -> list[BrokerOrderState]:
        """Fetch open/recent orders from the broker adapter."""
        if not self.broker_adapter:
            raise APIConnectionError("No broker adapter configured for reconciliation")
            
        try:
            raw_orders = await self.broker_adapter.get_open_orders()
            return [BrokerOrderState(**o) for o in raw_orders]
        except Exception as e:
            logger.error(f"Failed to fetch broker orders: {e}")
            raise APIConnectionError(f"Broker order fetch failed: {e}") from e

    async def get_internal_positions(self, session: AsyncSession) -> list[Position]:
        stmt = select(Position)
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def get_internal_open_orders(self, session: AsyncSession) -> list[Order]:
        # Open states from OrderStatus enum that are not terminal
        active_statuses = [
            "CREATED",
            "VALIDATED",
            "SUBMITTED",
            "PARTIALLY_FILLED",
            "CANCEL_REQUESTED",
            "PENDING",
        ]
        stmt = select(Order).where(Order.status.in_(active_statuses))
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def reconcile(self) -> ReconciliationResult:
        """
        Main reconciliation logic.
        Compares internal DB state with broker state bi-directionally.
        """
        logger.info("Starting execution reconciliation...")
        
        from backend.config import get_settings
        from backend.trading.trading_modes import TradingMode
        settings = get_settings()
        checkpoint_id: str | None = None

        if settings.TRADING_MODE == TradingMode.LIVE_AUTO:
            if not is_authoritative_live_auto_reconciliation(settings):
                self._halt_trading = True
                self._last_result = ReconciliationResult(
                    is_matched=False,
                    message="live_auto reconciliation requires the real broker environment.",
                )
                return self._last_result
            try:
                checkpoint_id = await start_reconciliation_checkpoint(
                    trading_mode=str(settings.TRADING_MODE),
                    broker_environment=str(settings.KIS_ENV),
                )
            except Exception:
                self._halt_trading = True
                logger.exception("Failed to create reconciliation evidence checkpoint")
                log_safety_violation(
                    violation_type="RECONCILIATION_EVIDENCE_START_FAILURE",
                    severity="CRITICAL",
                    details={"reason_code": "EVIDENCE_START_FAILURE"},
                )
                self._last_result = ReconciliationResult(
                    is_matched=False,
                    message="Reconciliation evidence could not be started. Halting trading.",
                )
                return self._last_result

            if not self.broker_adapter:
                self._halt_trading = True
                result = ReconciliationResult(
                    is_matched=False,
                    message="No broker adapter configured for live_auto reconciliation.",
                )
                return await self._finalize_checkpoint(
                    checkpoint_id,
                    result,
                    status=ReconciliationCheckpointStatus.ERROR,
                    reason_code="BROKER_ADAPTER_MISSING",
                    settings=settings,
                )

        # dry_run and paper_trading do not do external broker checks
        # internal-only lifecycle check: just ensure DB query succeeds
        if settings.TRADING_MODE in (TradingMode.DRY_RUN, TradingMode.PAPER_TRADING) or not self.broker_adapter:
            logger.info(f"Skipping broker reconciliation in offline mode: {settings.TRADING_MODE}")
            try:
                async with get_session() as session:
                    await self.get_internal_positions(session)
                    await self.get_internal_open_orders(session)
                self._halt_trading = False
                self._last_result = ReconciliationResult(
                    is_matched=True,
                    message=f"Internal state ok. Skipped broker reconciliation in {settings.TRADING_MODE}."
                )
                return self._last_result
            except Exception as e:
                self._halt_trading = True
                msg = f"Internal db check failed: {e}"
                logger.exception(msg)
                self._last_result = ReconciliationResult(is_matched=False, message=msg)
                return self._last_result

        try:
            broker_positions = await self.fetch_broker_positions()
            broker_orders = await self.fetch_broker_orders()
        except APIConnectionError as e:
            # Fail-closed on API errors
            self._halt_trading = True
            msg = f"Reconciliation failed due to API error: {e}. Halting trading."
            logger.error(msg)
            log_safety_violation(
                violation_type="RECONCILIATION_API_FAILURE",
                severity="CRITICAL",
                details={"error": str(e)}
            )
            await _enqueue_reconciliation_alert(
                settings,
                event_type="RECONCILIATION_API_FAILURE",
                message="Broker reconciliation API request failed",
                details={"reason_code": "BROKER_API_FAILURE"},
            )
            result = ReconciliationResult(
                is_matched=False, message=msg
            )
            return await self._finalize_checkpoint(
                checkpoint_id,
                result,
                status=ReconciliationCheckpointStatus.ERROR,
                reason_code="BROKER_API_FAILURE",
                settings=settings,
            )
        except Exception as e:
            self._halt_trading = True
            msg = f"Reconciliation failed due to unexpected error: {e}. Halting trading."
            logger.exception(msg)
            log_safety_violation(
                violation_type="RECONCILIATION_UNEXPECTED_FAILURE",
                severity="CRITICAL",
                details={"error": str(e)}
            )
            result = ReconciliationResult(
                is_matched=False, message=msg
            )
            return await self._finalize_checkpoint(
                checkpoint_id,
                result,
                status=ReconciliationCheckpointStatus.ERROR,
                reason_code="UNEXPECTED_RECONCILIATION_FAILURE",
                settings=settings,
            )

        broker_pos_map = {p.symbol: p for p in broker_positions}
        broker_ord_map = {o.client_order_id: o for o in broker_orders}

        mismatched_symbols = []
        mismatched_orders = []

        try:
            async with get_session() as session:
                internal_positions = await self.get_internal_positions(session)
                internal_orders = await self.get_internal_open_orders(session)

                internal_pos_map = {pos.symbol: pos for pos in internal_positions}
                internal_ord_map = {order.client_order_id: order for order in internal_orders}

                # Check positions: Internal vs Broker
                for symbol, pos in internal_pos_map.items():
                    broker_pos = broker_pos_map.get(symbol)
                    if not broker_pos:
                        if pos.quantity != 0:
                            mismatched_symbols.append(symbol)
                            logger.warning(f"Position mismatch: {symbol} exists internally (qty={pos.quantity}) but not at broker.")
                    else:
                        if pos.quantity != broker_pos.quantity:
                            mismatched_symbols.append(symbol)
                            logger.warning(f"Position mismatch: {symbol} internal qty {pos.quantity} vs broker qty {broker_pos.quantity}.")
                
                # Check positions: Broker vs Internal (catch broker positions missing internally)
                for symbol, broker_pos in broker_pos_map.items():
                    if symbol not in internal_pos_map:
                        if broker_pos.quantity != 0:
                            mismatched_symbols.append(symbol)
                            logger.warning(f"Position mismatch: {symbol} exists at broker (qty={broker_pos.quantity}) but not internally.")

                # Check open orders: Internal vs Broker
                for client_order_id, order in internal_ord_map.items():
                    broker_ord = broker_ord_map.get(client_order_id)
                    if not broker_ord:
                        mismatched_orders.append(client_order_id)
                        logger.warning(f"Order mismatch: {client_order_id} is OPEN internally but not found at broker.")
                    else:
                        if order.status != broker_ord.status:
                            mismatched_orders.append(client_order_id)
                            logger.warning(f"Order status mismatch: {client_order_id} internal {order.status} vs broker {broker_ord.status}.")
                            
                # Check open orders: Broker vs Internal
                for client_order_id, broker_ord in broker_ord_map.items():
                    if client_order_id not in internal_ord_map:
                        mismatched_orders.append(client_order_id)
                        logger.warning(f"Order mismatch: {client_order_id} exists at broker as OPEN but not internally.")

        except Exception as e:
            self._halt_trading = True
            msg = f"Reconciliation failed due to DB error: {e}. Halting trading."
            logger.exception(msg)
            log_safety_violation(
                violation_type="RECONCILIATION_DB_FAILURE",
                severity="CRITICAL",
                details={"error": str(e)}
            )
            result = ReconciliationResult(
                is_matched=False, message=msg
            )
            return await self._finalize_checkpoint(
                checkpoint_id,
                result,
                status=ReconciliationCheckpointStatus.ERROR,
                reason_code="INTERNAL_DB_FAILURE",
                settings=settings,
            )

        is_matched = len(mismatched_symbols) == 0 and len(mismatched_orders) == 0
        
        if not is_matched:
            self._halt_trading = True
            msg = f"Mismatch detected. Symbols: {mismatched_symbols}, Orders: {mismatched_orders}. Halting new orders."
            logger.error(msg)
            log_safety_violation(
                violation_type="RECONCILIATION_MISMATCH",
                severity="CRITICAL",
                details={
                    "mismatched_symbols": mismatched_symbols,
                    "mismatched_orders": mismatched_orders
                }
            )
            await _enqueue_reconciliation_alert(
                settings,
                event_type="RECONCILIATION_MISMATCH",
                message="Internal and broker state reconciliation found mismatches",
                details={
                    "mismatched_symbol_count": len(mismatched_symbols),
                    "mismatched_order_count": len(mismatched_orders),
                },
            )
        else:
            self._halt_trading = False
            msg = "Reconciliation successful. Internal and broker states match."
            logger.info(msg)

        result = ReconciliationResult(
            is_matched=is_matched,
            mismatched_symbols=mismatched_symbols,
            mismatched_orders=mismatched_orders,
            message=msg
        )

        return await self._finalize_checkpoint(
            checkpoint_id,
            result,
            status=(
                ReconciliationCheckpointStatus.CLEAN
                if is_matched
                else ReconciliationCheckpointStatus.MISMATCH
            ),
            reason_code=(
                "RECONCILIATION_CLEAN"
                if is_matched
                else "RECONCILIATION_MISMATCH"
            ),
            settings=settings,
        )

    async def _finalize_checkpoint(
        self,
        checkpoint_id: str | None,
        result: ReconciliationResult,
        *,
        status: ReconciliationCheckpointStatus,
        reason_code: str,
        settings: Any,
    ) -> ReconciliationResult:
        if checkpoint_id is None:
            self._last_result = result
            return result

        try:
            await complete_reconciliation_checkpoint(
                checkpoint_id,
                status=status,
                mismatched_symbols=result.mismatched_symbols,
                mismatched_orders=result.mismatched_orders,
                reason_code=reason_code,
                max_age_seconds=settings.LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS,
            )
        except Exception:
            self._halt_trading = True
            logger.exception("Failed to finalize reconciliation evidence checkpoint")
            log_safety_violation(
                violation_type="RECONCILIATION_EVIDENCE_FINALIZE_FAILURE",
                severity="CRITICAL",
                details={"reason_code": "EVIDENCE_FINALIZE_FAILURE"},
            )
            await _enqueue_reconciliation_alert(
                settings,
                event_type="RECONCILIATION_EVIDENCE_FINALIZE_FAILURE",
                message="Reconciliation evidence could not be finalized",
                details={"reason_code": "EVIDENCE_FINALIZE_FAILURE"},
            )
            self._last_result = ReconciliationResult(
                is_matched=False,
                mismatched_symbols=result.mismatched_symbols,
                mismatched_orders=result.mismatched_orders,
                message="Reconciliation evidence could not be finalized. Halting trading.",
            )
            return self._last_result

        self._last_result = result
        return result

    async def run_periodic_reconciliation(self, interval_seconds: int | None = None) -> None:
        """Runs reconciliation periodically."""
        if interval_seconds is None:
            from backend.config import get_settings

            interval_seconds = get_settings().RECONCILIATION_INTERVAL_SECONDS
        logger.info(f"Starting periodic reconciliation every {interval_seconds} seconds.")
        while True:
            try:
                await self.reconcile()
            except Exception as e:
                logger.exception(f"Unexpected error during periodic reconciliation: {e}")
                self._halt_trading = True
                log_safety_violation(
                    violation_type="PERIODIC_RECONCILIATION_FAILURE",
                    severity="CRITICAL",
                    details={"error": str(e)}
                )
            await asyncio.sleep(interval_seconds)


async def _enqueue_reconciliation_alert(
    settings: Any,
    *,
    event_type: str,
    message: str,
    details: dict[str, Any],
) -> None:
    from backend.alerts.facade import enqueue_operational_alert

    await enqueue_operational_alert(
        event_type=event_type,
        severity="CRITICAL",
        title=event_type.replace("_", " ").title(),
        message=message,
        trading_mode=str(settings.TRADING_MODE),
        entity_type="reconciliation",
        entity_id=event_type,
        dedupe_key=f"reconciliation:{event_type}",
        details=details,
    )
