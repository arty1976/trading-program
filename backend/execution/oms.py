"""Order Management System (OMS) & ID generators.

Responsible for ordering lifecycle operations, formatted ID generation,
audit trails, and pipeline integration.
"""

from __future__ import annotations

import hashlib
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

from backend.logging_utils import get_logger
from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from backend.security.masking import mask_string
from backend.trading.pipeline_context import TradingPipelineContext
from backend.orders.order_intent import OrderIntent
from backend.execution.order_state_machine import (
    OrderStateMachine,
    OrderStatus,
    OrderRecord,
    OrderStateError,
)
from backend.execution.broker_adapter import (
    BrokerAdapterPurpose,
    BrokerBoundaryError,
    validate_broker_adapter_binding,
)
from backend.utils.exceptions import KISOrderRejectedError

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


def generate_order_intent_id(
    strategy_id: str,
    symbol: str,
    side: str,
    run_id: str | None = None,
    date_str: str | None = None,
) -> str:
    """Generate a deterministic order_intent_id.

    Format: OI_{YYYYMMDD}_{strategy_id}_{symbol}_{side}_{intent_short_hash}
    Guarantees the length is <= 50 characters for DB string(50) compatibility.
    """
    if not date_str:
        now = datetime.now(KST)
        date_str = now.strftime("%Y%m%d")

    # Short hash based on inputs to ensure uniqueness
    hash_input = f"{run_id or ''}:{strategy_id}:{symbol}:{side}:{date_str}"
    short_hash = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()[:5].upper()

    # Truncate strategy_id if too long to guarantee 50-character limit
    # Max length budget: OI_(3) + YYYYMMDD(8) + _(1) + strat(max 15) + _(1) + symbol(6) + _(1) + side(4) + _(1) + hash(5) = 45 chars
    clean_strat = strategy_id.replace("_", "")[:15].upper()
    clean_side = side.upper()[:4]

    intent_id = f"OI_{date_str}_{clean_strat}_{symbol}_{clean_side}_{short_hash}"
    return intent_id[:50]


def generate_client_order_id(
    strategy_id: str,
    symbol: str,
    side: str,
    intent_id: str,
    rebalance_round: str = "01",
    version: str = "00",
    split_index: str = "01",
    date_str: str | None = None,
) -> str:
    """Generate client_order_id in standard KIS-compatible format.

    Format: YYYYMMDD_STRATEGY_SYMBOL_SIDE_Rxx_HASH_Vxx_Sxx
    Example: 20260619_MOM_005930_B_R01_7T9XZ_V00_S01
    Guarantees the length is <= 100 characters.
    """
    if not date_str:
        now = datetime.now(KST)
        date_str = now.strftime("%Y%m%d")

    # side code: BUY -> B, SELL -> S
    side_code = "B" if side.upper() == "BUY" else "S"

    # Extract 5 chars hash from intent_id
    hash_part = intent_id[-5:] if len(intent_id) >= 5 else intent_id[:5]

    # Truncate strategy ID if needed to fit under 100 chars
    clean_strat = strategy_id.upper()[:25]

    client_id = (
        f"{date_str}_{clean_strat}_{symbol}_{side_code}"
        f"_R{rebalance_round}_{hash_part}_V{version}_S{split_index}"
    )
    return client_id[:100]


class OrderManagementSystem:
    """Order Management System managing state transition workflow and persistence."""

    def __init__(
        self,
        state_machine: OrderStateMachine | None = None,
        broker_adapter: Any | None = None,
        safety_latch_service: Any | None = None,
    ) -> None:
        self.state_machine = state_machine or OrderStateMachine()
        self.broker_adapter = broker_adapter
        if safety_latch_service is None:
            from backend.risk.safety_latch import DurableSafetyLatchService

            safety_latch_service = DurableSafetyLatchService()
        self.safety_latch_service = safety_latch_service

    async def _log_safety_latch_audit(
        self,
        context: TradingPipelineContext,
        symbol: str,
        reason: str,
    ) -> None:
        """Persist an audit event when the safety latch blocks an order."""
        try:
            event = AuditEvent(
                event_type="OMS_SAFETY_LATCH_BLOCKED",
                status="BLOCKED",
                symbol=symbol,
                trading_mode=context.trading_mode,
                blocked_stage="OMS_SAFETY_LATCH",
                reason=reason,
                warnings=[],
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(event)
            await save_audit_event_to_db(event)
        except Exception as audit_exc:
            logger.error(
                "[OMS] Failed to write audit log for safety latch block: %s",
                mask_string(audit_exc),
            )

    @staticmethod
    async def _enqueue_order_alert(
        context: TradingPipelineContext,
        *,
        event_type: str,
        severity: str,
        title: str,
        message: str,
        symbol: str,
        entity_id: str | None,
    ) -> None:
        from backend.alerts.facade import enqueue_operational_alert

        await enqueue_operational_alert(
            event_type=event_type,
            severity=severity,
            title=title,
            message=message,
            symbol=symbol,
            trading_mode=str(context.trading_mode),
            run_id=context.run_id,
            strategy_id=context.strategy_id,
            entity_type="order",
            entity_id=entity_id,
            dedupe_key=f"{event_type}:{entity_id or symbol}",
            details={},
            require_persistence_in_live=True,
        )

    async def submit_order_intent(
        self,
        context: TradingPipelineContext,
        order_intent_or_dict: OrderIntent | dict[str, Any],
    ) -> OrderRecord:
        """Process an OrderIntent or dict proposal through lifecycle transitions.

        Enforces CREATED -> VALIDATED -> SUBMITTED transitions with DB persistence
        and idempotency. If a broker adapter is configured, submits the order to KIS.
        """
        # Convert dict to OrderIntent if needed
        if isinstance(order_intent_or_dict, dict):
            # Read or assign standard fields
            symbol = order_intent_or_dict.get("symbol")
            side = order_intent_or_dict.get("side")
            decision = order_intent_or_dict.get("decision") or side
            quantity = int(order_intent_or_dict.get("quantity", 0))
            price = float(order_intent_or_dict.get("price", 0.0))
            strategy_id = order_intent_or_dict.get("strategy_id") or context.strategy_id
            run_id = order_intent_or_dict.get("run_id") or context.run_id
            
            # Read optional/resolved identifiers
            intent_id = order_intent_or_dict.get("order_intent_id")
            client_order_id = order_intent_or_dict.get("client_order_id")
        else:
            symbol = order_intent_or_dict.symbol
            side = order_intent_or_dict.side
            decision = order_intent_or_dict.decision
            quantity = order_intent_or_dict.quantity
            price = float(order_intent_or_dict.price)
            strategy_id = order_intent_or_dict.strategy_id
            run_id = order_intent_or_dict.run_id
            
            intent_id = getattr(order_intent_or_dict, "order_intent_id", None)
            client_order_id = order_intent_or_dict.client_order_id

        # Defense in depth: exhausted critical alerts block live orders.
        try:
            from backend.alerts.facade import ensure_alert_delivery_ready

            await ensure_alert_delivery_ready(str(context.trading_mode))
        except Exception as exc:
            raise OrderStateError(
                "Critical alert delivery is failed or unavailable"
            ) from exc

        # No order record or broker call may precede this latch check.
        try:
            await self.safety_latch_service.assert_clear()
        except Exception as exc:
            reason = "Durable safety-latch state is tripped or unavailable"
            logger.error("[OMS] %s", reason)
            await self._log_safety_latch_audit(context, symbol or "UNKNOWN", reason)
            await self._enqueue_order_alert(
                context,
                event_type="ORDER_ERROR",
                severity="CRITICAL",
                title="OMS blocked by runtime safety latch",
                message=reason,
                symbol=symbol or "UNKNOWN",
                entity_id=client_order_id,
            )
            raise OrderStateError(reason) from exc

        # 1. Deterministic ID generation
        if not intent_id:
            intent_id = generate_order_intent_id(
                strategy_id=strategy_id,
                symbol=symbol,
                side=side,
                run_id=run_id,
            )

        if not client_order_id:
            client_order_id = generate_client_order_id(
                strategy_id=strategy_id,
                symbol=symbol,
                side=side,
                intent_id=intent_id,
            )

        # 2. Stage 1: CREATED (Persistent Creation & Idempotency)
        logger.info(
            f"[OMS] Creating order: intent={intent_id}, client={client_order_id}, status=CREATED"
        )
        try:
            record = await self.state_machine.create_order_persistent(
                order_intent_id=intent_id,
                symbol=symbol,
                client_order_id=client_order_id,
                decision=decision,
                quantity=quantity,
                price=price,
            )
        except OrderStateError as e:
            logger.error(f"[OMS] Idempotency block for intent {intent_id}: {e}")
            raise
        except Exception as exc:
            await self._enqueue_order_alert(
                context,
                event_type="ORDER_ERROR",
                severity="CRITICAL",
                title="OMS order persistence failed",
                message="OMS could not create the persistent order record",
                symbol=symbol or "UNKNOWN",
                entity_id=client_order_id or intent_id,
            )
            raise OrderStateError("OMS order persistence failed") from exc

        # If it was loaded from DB and is already past CREATED, return it
        if record.status not in (OrderStatus.CREATED, OrderStatus.PENDING):
            logger.info(
                f"[OMS] Order {client_order_id} already exists in state {record.status}. Returning cached."
            )
            return record

        # Real order submission remains structurally unavailable in P3-11.
        if context.trading_mode in ("live_approval", "live_auto"):
            try:
                validate_broker_adapter_binding(
                    self.broker_adapter,
                    trading_mode=context.trading_mode,
                    purpose=BrokerAdapterPurpose.ORDER_SUBMISSION,
                )
            except BrokerBoundaryError as exc:
                logger.error("[OMS] Real broker order submission blocked by P3-11 boundary")
                await self.state_machine.transition_persistent(
                    client_order_id=client_order_id,
                    new_status=OrderStatus.ERROR,
                    expected_current_status=OrderStatus.CREATED,
                )
                await self._enqueue_order_alert(
                    context,
                    event_type="BROKER_BOUNDARY_BLOCKED",
                    severity="CRITICAL",
                    title="Real broker order boundary blocked",
                    message="OMS prevented a real broker order submission",
                    symbol=symbol,
                    entity_id=client_order_id,
                )
                raise OrderStateError(str(exc)) from exc

            await self.state_machine.transition_persistent(
                client_order_id=client_order_id,
                new_status=OrderStatus.ERROR,
                expected_current_status=OrderStatus.CREATED,
            )
            await self._enqueue_order_alert(
                context,
                event_type="BROKER_BOUNDARY_BLOCKED",
                severity="CRITICAL",
                title="Real broker order submission disabled",
                message="OMS real broker submission capability remains disabled",
                symbol=symbol,
                entity_id=client_order_id,
            )
            raise OrderStateError("Real broker order submission remains disabled")

        if context.trading_mode == "kis_virtual" and self.broker_adapter is None:
            logger.error("[OMS] kis_virtual mode requires a valid broker_adapter. Fail-closed.")
            await self.state_machine.transition_persistent(
                client_order_id=client_order_id,
                new_status=OrderStatus.ERROR,
                expected_current_status=OrderStatus.CREATED,
            )
            raise OrderStateError("kis_virtual requires broker_adapter")

        if context.trading_mode == "kis_virtual":
            try:
                validate_broker_adapter_binding(
                    self.broker_adapter,
                    trading_mode=context.trading_mode,
                    purpose=BrokerAdapterPurpose.ORDER_SUBMISSION,
                )
            except BrokerBoundaryError as exc:
                await self.state_machine.transition_persistent(
                    client_order_id=client_order_id,
                    new_status=OrderStatus.ERROR,
                    expected_current_status=OrderStatus.CREATED,
                )
                raise OrderStateError(str(exc)) from exc

        # 3. Stage 2: VALIDATED
        logger.info(f"[OMS] Transitioning order {client_order_id} to VALIDATED")
        record = await self.state_machine.transition_persistent(
            client_order_id=client_order_id,
            new_status=OrderStatus.VALIDATED,
            expected_current_status=OrderStatus.CREATED,
        )

        # 4. Submit order via broker adapter if available
        broker_order_id = None
        if self.broker_adapter is not None:
            logger.info(f"[OMS] Submitting order {client_order_id} to broker adapter...")
            try:
                resp = await self.broker_adapter.submit_order(
                    symbol=symbol,
                    decision=decision,
                    quantity=quantity,
                    price=price,
                    client_order_id=client_order_id,
                )
                broker_order_id = resp.get("broker_order_id")
                if not broker_order_id:
                    raise OrderStateError("Broker response missing broker_order_id")
            except KISOrderRejectedError as e:
                logger.warning(f"[OMS] KIS rejected order {client_order_id}: {e}")
                await self.state_machine.transition_persistent(
                    client_order_id=client_order_id,
                    new_status=OrderStatus.REJECTED,
                    expected_current_status=OrderStatus.VALIDATED,
                )
                await self._enqueue_order_alert(
                    context,
                    event_type="ORDER_REJECTED",
                    severity="WARNING",
                    title="Broker rejected order",
                    message="Broker rejected the submitted order",
                    symbol=symbol,
                    entity_id=client_order_id,
                )
                raise
            except Exception as e:
                logger.error(f"[OMS] Broker submission failed for {client_order_id}: {e}")
                # Transition order to ERROR state on failure
                await self.state_machine.transition_persistent(
                    client_order_id=client_order_id,
                    new_status=OrderStatus.ERROR,
                    expected_current_status=OrderStatus.VALIDATED,
                )
                await self._enqueue_order_alert(
                    context,
                    event_type="ORDER_ERROR",
                    severity="CRITICAL",
                    title="Broker order submission failed",
                    message="OMS broker submission ended in ERROR",
                    symbol=symbol,
                    entity_id=client_order_id,
                )
                raise

        # 5. Stage 3: SUBMITTED
        logger.info(f"[OMS] Transitioning order {client_order_id} to SUBMITTED")
        record = await self.state_machine.transition_persistent(
            client_order_id=client_order_id,
            new_status=OrderStatus.SUBMITTED,
            expected_current_status=OrderStatus.VALIDATED,
            broker_order_id=broker_order_id,
        )

        return record


def create_oms_submit_fn(oms: OrderManagementSystem):
    """Factory to generate a pipeline-compatible oms_submit_fn wrapper."""

    async def _oms_submit_fn(
        context: TradingPipelineContext,
        order_intent_or_dict: OrderIntent | dict[str, Any],
    ) -> OrderRecord:
        return await oms.submit_order_intent(context, order_intent_or_dict)

    return _oms_submit_fn
