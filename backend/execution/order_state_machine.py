"""
Order State Machine & Idempotency Manager.

Manages the lifecycle of trading orders, enforcing valid state transitions
and ensuring idempotency through order_intent_id and client_order_id mapping.
"""

import uuid
from datetime import datetime
from enum import Enum
from zoneinfo import ZoneInfo
from typing import Any

from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.logging_utils import get_logger
from backend.utils.exceptions import OrderExecutionError

logger = get_logger(__name__)


class OrderStatus(str, Enum):
    """Enumeration of all possible order states."""
    # Legacy / Backward compatibility
    PENDING = "PENDING"
    CANCELED = "CANCELED"

    # New standard lifecycles
    CREATED = "CREATED"
    VALIDATED = "VALIDATED"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    ERROR = "ERROR"


def normalize_order_status(status: OrderStatus | str) -> OrderStatus:
    """Normalize legacy order status values to new standard values."""
    if isinstance(status, str):
        status_str = status
    else:
        status_str = status.value
    if status_str == "PENDING":
        return OrderStatus.CREATED
    if status_str == "CANCELED":
        return OrderStatus.CANCELLED
    return OrderStatus(status_str)


# Define valid state transitions to enforce the state machine contract
VALID_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.CREATED: {
        OrderStatus.VALIDATED,
        OrderStatus.REJECTED,
        OrderStatus.CANCELLED,
        OrderStatus.ERROR,
    },
    OrderStatus.VALIDATED: {
        OrderStatus.SUBMITTED,
        OrderStatus.REJECTED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.ERROR,
    },
    OrderStatus.SUBMITTED: {
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.FILLED,
        OrderStatus.CANCEL_REQUESTED,
        OrderStatus.CANCELLED,
        OrderStatus.REJECTED,
        OrderStatus.EXPIRED,
        OrderStatus.ERROR,
    },
    OrderStatus.PARTIALLY_FILLED: {
        OrderStatus.FILLED,
        OrderStatus.CANCEL_REQUESTED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.ERROR,
    },
    OrderStatus.CANCEL_REQUESTED: {
        OrderStatus.CANCELLED,
        OrderStatus.FILLED,
        OrderStatus.ERROR,
    },
    # Legacy support
    OrderStatus.PENDING: {
        OrderStatus.VALIDATED,
        OrderStatus.SUBMITTED,
        OrderStatus.REJECTED,
        OrderStatus.CANCELLED,
        OrderStatus.CANCELED,
        OrderStatus.ERROR,
    },
    # Terminal states
    OrderStatus.FILLED: set(),
    OrderStatus.REJECTED: set(),
    OrderStatus.CANCELLED: set(),
    OrderStatus.CANCELED: set(),  # Legacy
    OrderStatus.EXPIRED: set(),
    OrderStatus.ERROR: set(),
}

TERMINAL_STATES: set[OrderStatus] = {
    OrderStatus.FILLED,
    OrderStatus.REJECTED,
    OrderStatus.CANCELLED,
    OrderStatus.CANCELED,  # Legacy
    OrderStatus.EXPIRED,
    OrderStatus.ERROR,
}


class OrderStateError(OrderExecutionError):
    """Raised when an invalid state transition or idempotency violation occurs."""
    pass


class OrderRecord(BaseModel):
    """Immutable-style record of an order's current state and metadata."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    order_intent_id: str
    client_order_id: str
    symbol: str
    decision: str = "BUY"
    quantity: int = 0
    price: float = 0.0
    status: OrderStatus = OrderStatus.CREATED
    broker_order_id: str | None = None
    filled_quantity: int = 0
    avg_fill_price: float | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(ZoneInfo("Asia/Seoul")))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(ZoneInfo("Asia/Seoul")))


class OrderStateMachine:
    """
    Core Order State Machine managing order states, idempotency, and safe transitions.
    
    - Idempotency: Maps `order_intent_id` (the AI/strategy decision) to one or more 
      `client_order_id`s (the actual broker submissions). Prevents duplicate active 
      orders for the same intent.
    - Safe Transitions: Enforces a strict directed acyclic graph of state transitions.
    """
    
    def __init__(self) -> None:
        # Maps client_order_id -> OrderRecord
        self._orders_by_client_id: dict[str, OrderRecord] = {}
        # Maps order_intent_id -> List[client_order_id]
        self._intent_to_client_ids: dict[str, list[str]] = {}
        
    def create_order(
        self, 
        order_intent_id: str, 
        symbol: str, 
        client_order_id: str | None = None,
        decision: str = "BUY",
        quantity: int = 0,
        price: float = 0.0,
    ) -> OrderRecord:
        """
        Creates a new order in CREATED state.
        
        Enforces idempotency:
        1. If the exact `client_order_id` already exists, returns the existing record.
        2. If any order already exists for the `order_intent_id`, raises an
           OrderStateError. A new decision must use a new immutable intent ID.
        """
        if client_order_id is None:
            client_order_id = str(uuid.uuid4())
            
        # 1. Idempotent creation by client_order_id
        if client_order_id in self._orders_by_client_id:
            existing = self._orders_by_client_id[client_order_id]
            if existing.order_intent_id != order_intent_id or existing.symbol != symbol:
                raise OrderStateError(
                    f"client_order_id {client_order_id} is already bound to a different order"
                )
            logger.info(f"Idempotent create: client_order_id {client_order_id} already exists.")
            return existing
            
        # 2. Persistently reserve each intent ID for one broker submission.
        if order_intent_id in self._intent_to_client_ids:
            existing_cid = self._intent_to_client_ids[order_intent_id][0]
            raise OrderStateError(
                f"Order {existing_cid} already exists for intent {order_intent_id}. "
                "A new decision must use a new order_intent_id."
            )
                    
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        record = OrderRecord(
            order_intent_id=order_intent_id,
            client_order_id=client_order_id,
            symbol=symbol,
            decision=decision,
            quantity=quantity,
            price=price,
            status=OrderStatus.CREATED,
            created_at=now,
            updated_at=now
        )
        
        self._orders_by_client_id[client_order_id] = record
        self._intent_to_client_ids.setdefault(order_intent_id, []).append(client_order_id)
        
        logger.info(f"Order created: intent={order_intent_id}, client={client_order_id}, symbol={symbol}, status=CREATED")
        return record
        
    def transition(
        self, 
        client_order_id: str, 
        new_status: OrderStatus, 
        expected_current_status: OrderStatus | None = None,
        broker_order_id: str | None = None,
        filled_quantity: int | None = None,
        avg_fill_price: float | None = None,
    ) -> OrderRecord:
        """
        Transitions an order to a new status. 
        
        Enforces:
        1. Existence of the order.
        2. Optimistic concurrency (if expected_current_status is provided).
        3. Valid state machine transitions.
        """
        if client_order_id not in self._orders_by_client_id:
            raise OrderStateError(f"Order with client_order_id {client_order_id} not found.")
            
        record = self._orders_by_client_id[client_order_id]
        
        # Normalize statuses for comparison
        prev_status = normalize_order_status(record.status)
        norm_new_status = normalize_order_status(new_status)

        if expected_current_status is not None:
            norm_expected = normalize_order_status(expected_current_status)
            if prev_status != norm_expected:
                 raise OrderStateError(
                    f"Concurrent modification detected for {client_order_id}: "
                    f"expected {expected_current_status}, found {record.status}"
                )
            
        if norm_new_status not in VALID_TRANSITIONS.get(prev_status, set()):
            raise OrderStateError(
                f"Invalid state transition for {client_order_id}: "
                f"{record.status} -> {new_status}"
            )
            
        record.status = norm_new_status
        record.updated_at = datetime.now(ZoneInfo("Asia/Seoul"))
        
        if broker_order_id is not None:
            record.broker_order_id = broker_order_id
        if filled_quantity is not None:
            record.filled_quantity = filled_quantity
        if avg_fill_price is not None:
            record.avg_fill_price = avg_fill_price
        
        logger.info(f"Order transitioned: client={client_order_id}, {prev_status} -> {norm_new_status}")
        return record

    async def transition_persistent(
        self,
        client_order_id: str,
        new_status: OrderStatus,
        expected_current_status: OrderStatus | None = None,
        broker_order_id: str | None = None,
        filled_quantity: int | None = None,
        avg_fill_price: float | None = None,
    ) -> OrderRecord:
        """Transitions an order to a new status and persists the change to the database."""
        from backend.db.models import Order, AuditLog
        from backend.db.session import get_session

        # Memory state transition validation & apply
        self.transition(
            client_order_id=client_order_id,
            new_status=new_status,
            expected_current_status=expected_current_status,
            broker_order_id=broker_order_id,
            filled_quantity=filled_quantity,
            avg_fill_price=avg_fill_price,
        )

        record = self._orders_by_client_id[client_order_id]
        norm_new_status = normalize_order_status(new_status)

        async with get_session() as session:
            db_order = await session.scalar(
                select(Order).where(Order.client_order_id == client_order_id)
            )
            if db_order is None:
                raise OrderStateError(f"Persistent order with client_order_id {client_order_id} not found in DB.")

            old_status = db_order.status
            db_order.status = norm_new_status.value
            db_order.updated_at = datetime.now(ZoneInfo("Asia/Seoul"))
            if broker_order_id is not None:
                db_order.broker_order_id = broker_order_id

            # Record AuditLog
            audit = AuditLog(
                action="ORDER_STATUS_CHANGED",
                entity_type="Order",
                entity_id=client_order_id,
                details={
                    "order_intent_id": record.order_intent_id,
                    "symbol": record.symbol,
                    "previous_status": old_status,
                    "new_status": norm_new_status.value,
                    "broker_order_id": broker_order_id,
                    "filled_quantity": filled_quantity,
                    "avg_fill_price": avg_fill_price,
                }
            )
            session.add(audit)
            await session.flush()

            return self._remember_db_order(db_order)

    def get_order(self, client_order_id: str) -> OrderRecord | None:
        """Retrieves an order by its client_order_id."""
        return self._orders_by_client_id.get(client_order_id)
        
    def get_orders_by_intent(self, order_intent_id: str) -> list[OrderRecord]:
        """Retrieves all order submissions associated with a specific order_intent_id."""
        client_ids = self._intent_to_client_ids.get(order_intent_id, [])
        return [self._orders_by_client_id[cid] for cid in client_ids]
        
    def get_active_orders(self) -> list[OrderRecord]:
        """Returns all orders that are not in a terminal state."""
        return [
            record for record in self._orders_by_client_id.values()
            if record.status not in TERMINAL_STATES
        ]

    async def create_order_persistent(
        self,
        order_intent_id: str,
        symbol: str,
        client_order_id: str | None = None,
        decision: str = "BUY",
        quantity: int = 0,
        price: float = 0.0,
    ) -> OrderRecord:
        """Create an order with database-enforced idempotency across restarts."""
        from backend.db.models import Order
        from backend.db.session import get_session

        client_order_id = client_order_id or str(uuid.uuid4())
        async with get_session() as session:
            existing_client = await session.scalar(
                select(Order).where(Order.client_order_id == client_order_id)
            )
            if existing_client is not None:
                if (
                    existing_client.order_intent_id != order_intent_id
                    or existing_client.symbol != symbol
                ):
                    raise OrderStateError(
                        f"client_order_id {client_order_id} is already bound to a different order"
                    )
                return self._remember_db_order(existing_client)

            existing_intent = await session.scalar(
                select(Order).where(Order.order_intent_id == order_intent_id)
            )
            if existing_intent is not None:
                raise OrderStateError(
                    f"Order intent {order_intent_id} already has client order "
                    f"{existing_intent.client_order_id}"
                )

            db_order = Order(
                order_intent_id=order_intent_id,
                client_order_id=client_order_id,
                symbol=symbol,
                decision=decision,
                quantity=quantity,
                price=price,
                status=OrderStatus.CREATED.value,
            )
            session.add(db_order)
            try:
                await session.flush()
            except IntegrityError as e:
                raise OrderStateError(
                    f"Duplicate persistent order identifier for intent {order_intent_id}"
                ) from e
            return self._remember_db_order(db_order)

    def _remember_db_order(self, db_order: Any) -> OrderRecord:
        # Normalize status when reading from DB
        norm_status = normalize_order_status(db_order.status)
        record = OrderRecord(
            order_intent_id=db_order.order_intent_id,
            client_order_id=db_order.client_order_id,
            symbol=db_order.symbol,
            decision=db_order.decision,
            quantity=db_order.quantity,
            price=float(db_order.price),
            status=norm_status,
            broker_order_id=db_order.broker_order_id,
            created_at=db_order.created_at or datetime.now(ZoneInfo("Asia/Seoul")),
            updated_at=db_order.updated_at or datetime.now(ZoneInfo("Asia/Seoul")),
        )
        self._orders_by_client_id[record.client_order_id] = record
        client_ids = self._intent_to_client_ids.setdefault(record.order_intent_id, [])
        if record.client_order_id not in client_ids:
            client_ids.append(record.client_order_id)
        return record
