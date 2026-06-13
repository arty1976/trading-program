import pytest
from backend.execution.order_state_machine import (
    OrderStateMachine,
    OrderStatus,
    OrderStateError,
    VALID_TRANSITIONS,
    TERMINAL_STATES,
)


@pytest.fixture
def osm():
    """Fixture to provide a fresh OrderStateMachine instance."""
    return OrderStateMachine()


def test_create_order_success(osm):
    """Test successful creation of an order in PENDING state."""
    record = osm.create_order(
        order_intent_id="intent-1",
        symbol="005930",
        client_order_id="client-1",
        decision="BUY",
        quantity=10,
        price=70000.0
    )
    assert record.status == OrderStatus.PENDING
    assert record.order_intent_id == "intent-1"
    assert record.client_order_id == "client-1"
    assert record.symbol == "005930"
    assert record.decision == "BUY"
    assert record.quantity == 10
    assert record.price == 70000.0


def test_create_order_auto_generates_client_id(osm):
    """Test that client_order_id is auto-generated if not provided."""
    record = osm.create_order(order_intent_id="intent-2", symbol="000660")
    assert record.client_order_id is not None
    assert len(record.client_order_id) > 0


def test_idempotency_by_client_order_id(osm):
    """Test idempotent creation: same client_order_id returns existing record."""
    rec1 = osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    rec2 = osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    assert rec1 is rec2


def test_idempotency_rejects_duplicate_active_intent(osm):
    """Test that creating a new order for an active intent raises OrderStateError."""
    osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    with pytest.raises(OrderStateError, match="Active order .* already exists for intent"):
        osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-2")


def test_idempotency_allows_new_order_after_terminal(osm):
    """Test that a new order can be created for an intent if previous order is terminal."""
    osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    osm.transition("c-1", OrderStatus.SUBMITTED)
    osm.transition("c-1", OrderStatus.FILLED)
    
    rec2 = osm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-2")
    assert rec2.client_order_id == "c-2"
    assert rec2.status == OrderStatus.PENDING


def test_valid_transition_pending_to_submitted(osm):
    """Test valid transition from PENDING to SUBMITTED."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    updated = osm.transition("c-1", OrderStatus.SUBMITTED, broker_order_id="broker-123")
    assert updated.status == OrderStatus.SUBMITTED
    assert updated.broker_order_id == "broker-123"


def test_valid_transition_submitted_to_filled(osm):
    """Test valid transition from SUBMITTED to FILLED with execution details."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    osm.transition("c-1", OrderStatus.SUBMITTED)
    updated = osm.transition("c-1", OrderStatus.FILLED, filled_quantity=10, avg_fill_price=70000.0)
    assert updated.status == OrderStatus.FILLED
    assert updated.filled_quantity == 10
    assert updated.avg_fill_price == 70000.0


def test_invalid_transition_pending_to_filled(osm):
    """Test invalid direct transition from PENDING to FILLED (must go through SUBMITTED)."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    with pytest.raises(OrderStateError, match="Invalid state transition"):
        osm.transition("c-1", OrderStatus.FILLED)


def test_invalid_transition_from_terminal_state(osm):
    """Test that no transitions are allowed from a terminal state (e.g., REJECTED)."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    osm.transition("c-1", OrderStatus.REJECTED)
    with pytest.raises(OrderStateError, match="Invalid state transition"):
        osm.transition("c-1", OrderStatus.SUBMITTED)


def test_transition_order_not_found(osm):
    """Test that transitioning a non-existent order raises OrderStateError."""
    with pytest.raises(OrderStateError, match="not found"):
        osm.transition("non-existent", OrderStatus.SUBMITTED)


def test_optimistic_concurrency_check(osm):
    """Test optimistic concurrency control via expected_current_status."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    osm.transition("c-1", OrderStatus.SUBMITTED)
    
    with pytest.raises(OrderStateError, match="Concurrent modification detected"):
        osm.transition(
            "c-1", 
            OrderStatus.FILLED, 
            expected_current_status=OrderStatus.PENDING
        )


def test_get_order(osm):
    """Test retrieving an order by client_order_id."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    assert osm.get_order("c-1") is not None
    assert osm.get_order("c-2") is None


def test_get_orders_by_intent(osm):
    """Test retrieving all orders associated with a specific order_intent_id."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    osm.transition("c-1", OrderStatus.REJECTED)
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-2")
    
    orders = osm.get_orders_by_intent("i-1")
    assert len(orders) == 2
    assert {o.client_order_id for o in orders} == {"c-1", "c-2"}


def test_get_active_orders(osm):
    """Test filtering and retrieving only non-terminal active orders."""
    osm.create_order(order_intent_id="i-1", symbol="005930", client_order_id="c-1")
    osm.create_order(order_intent_id="i-2", symbol="000660", client_order_id="c-2")
    osm.transition("c-2", OrderStatus.SUBMITTED)
    osm.transition("c-2", OrderStatus.FILLED)
    
    active = osm.get_active_orders()
    assert len(active) == 1
    assert active[0].client_order_id == "c-1"
