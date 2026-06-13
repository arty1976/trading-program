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

from backend.logging_utils import get_logger
from backend.utils.exceptions import OrderExecutionError

logger = get_logger(__name__)


class OrderStatus(str, Enum):
    """Enumeration of all possible order states."""
    PENDING = "PENDING"
    SUBMITTED = "SUBMITTED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELED = "CANCELED"
    ERROR = "ERROR"


# Define valid state transitions to enforce the state machine contract
VALID_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.PENDING: {
        OrderStatus.SUBMITTED, 
        OrderStatus.REJECTED, 
        OrderStatus.CANCELED, 
        OrderStatus.ERROR
    },
    OrderStatus.SUBMITTED: {
        OrderStatus.PARTIALLY_FILLED, 
        OrderStatus.FILLED, 
        OrderStatus.REJECTED, 
        OrderStatus.CANCELED, 
        OrderStatus.ERROR
    },
    OrderStatus.PARTIALLY_FILLED: {
        OrderStatus.FILLED, 
        OrderStatus.CANCELED, 
        OrderStatus.ERROR
    },
    OrderStatus.FILLED: set(),
    OrderStatus.REJECTED: set(),
    OrderStatus.CANCELED: set(),
    OrderStatus.ERROR: set(),
}

TERMINAL_STATES: set[OrderStatus] = {
    OrderStatus.FILLED, 
    OrderStatus.REJECTED, 
    OrderStatus.CANCELED, 
    OrderStatus.ERROR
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
    status: OrderStatus = OrderStatus.PENDING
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
        Creates a new order in PENDING state.
        
        Enforces idempotency:
        1. If the exact `client_order_id` already exists, returns the existing record.
        2. If an active (non-terminal) order already exists for the `order_intent_id`,
           raises an OrderStateError to prevent duplicate concurrent executions.
        """
        if client_order_id is None:
            client_order_id = str(uuid.uuid4())
            
        # 1. Idempotent creation by client_order_id
        if client_order_id in self._orders_by_client_id:
            logger.info(f"Idempotent create: client_order_id {client_order_id} already exists.")
            return self._orders_by_client_id[client_order_id]
            
        # 2. Check for active orders under the same intent
        if order_intent_id in self._intent_to_client_ids:
            for existing_cid in self._intent_to_client_ids[order_intent_id]:
                existing_order = self._orders_by_client_id[existing_cid]
                if existing_order.status not in TERMINAL_STATES:
                    raise OrderStateError(
                        f"Active order {existing_cid} (status={existing_order.status}) already exists "
                        f"for intent {order_intent_id}. Cannot create a new order while active."
                    )
                    
        now = datetime.now(ZoneInfo("Asia/Seoul"))
        record = OrderRecord(
            order_intent_id=order_intent_id,
            client_order_id=client_order_id,
            symbol=symbol,
            decision=decision,
            quantity=quantity,
            price=price,
            status=OrderStatus.PENDING,
            created_at=now,
            updated_at=now
        )
        
        self._orders_by_client_id[client_order_id] = record
        self._intent_to_client_ids.setdefault(order_intent_id, []).append(client_order_id)
        
        logger.info(f"Order created: intent={order_intent_id}, client={client_order_id}, symbol={symbol}, status=PENDING")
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
        prev_status = record.status
        
        if expected_current_status is not None and prev_status != expected_current_status:
             raise OrderStateError(
                f"Concurrent modification detected for {client_order_id}: "
                f"expected {expected_current_status}, found {prev_status}"
            )
            
        if new_status not in VALID_TRANSITIONS[prev_status]:
            raise OrderStateError(
                f"Invalid state transition for {client_order_id}: "
                f"{prev_status} -> {new_status}"
            )
            
        record.status = new_status
        record.updated_at = datetime.now(ZoneInfo("Asia/Seoul"))
        
        if broker_order_id is not None:
            record.broker_order_id = broker_order_id
        if filled_quantity is not None:
            record.filled_quantity = filled_quantity
        if avg_fill_price is not None:
            record.avg_fill_price = avg_fill_price
        
        logger.info(f"Order transitioned: client={client_order_id}, {prev_status} -> {new_status}")
        return record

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
