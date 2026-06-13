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
    return OrderStateMachine()


# --- Fail-First: Invalid State Transitions ---


def test_invalid_transition_pending_to_filled_directly(osm):
    """PENDING -> FILLED is not allowed, must go through SUBMITTED."""
    osm.create_order("intent-1", "005930", "client-1")
    with pytest.raises(OrderStateError, match="Invalid state transition"):
        osm.transition("client-1", OrderStatus.FILLED)


def test_invalid_transition_from_terminal_state(osm):
    """Terminal states cannot transition to any other state."""
    osm.create_order("intent-1", "005930", "client-1")
    osm.transition("client-1", OrderStatus.REJECTED)
    with pytest.raises(OrderStateError, match="Invalid state transition"):
        osm.transition("client-1", OrderStatus.PENDING)


def test_transition_nonexistent_order(osm):
    """Transitioning an order that doesn't exist raises OrderStateError."""
    with pytest.raises(OrderStateError, match="not found"):
        osm.transition("ghost-order", OrderStatus.SUBMITTED)


def test_transition_optimistic_concurrency_failure(osm):
    """Expected current status mismatch raises OrderStateError."""
    osm.create_order("intent-1", "005930", "client-1")
    osm.transition("client-1", OrderStatus.SUBMITTED)
    with pytest.raises(OrderStateError, match="Concurrent modification detected"):
        osm.transition(
            "client-1", OrderStatus.FILLED, expected_current_status=OrderStatus.PENDING
        )


# --- Idempotency & Duplicate Orders ---


def test_idempotent_creation_by_client_order_id(osm):
    """Creating an order with an existing client_order_id returns the existing record."""
    r1 = osm.create_order("intent-1", "005930", "client-1")
    r2 = osm.create_order("intent-99", "999999", "client-1")
    assert r1 is r2
    assert r2.order_intent_id == "intent-1"


def test_duplicate_active_intent_raises_error(osm):
    """Cannot create a new order for an intent that already has an active order."""
    osm.create_order("intent-1", "005930", "client-1")
    with pytest.raises(OrderStateError, match="Active order .* already exists for intent"):
        osm.create_order("intent-1", "005930", "client-2")


def test_allow_new_order_after_intent_terminal(osm):
    """Can create a new order for an intent if the previous order reached a terminal state."""
    osm.create_order("intent-1", "005930", "client-1")
    osm.transition("client-1", OrderStatus.SUBMITTED)
    osm.transition("client-1", OrderStatus.FILLED)

    r2 = osm.create_order("intent-1", "005930", "client-2")
    assert r2.client_order_id == "client-2"
    assert r2.status == OrderStatus.PENDING


# --- Valid State Transitions ---


def test_happy_path_full_lifecycle(osm):
    """Test a standard successful order lifecycle."""
    r = osm.create_order("intent-1", "005930", "client-1")
    assert r.status == OrderStatus.PENDING

    r = osm.transition("client-1", OrderStatus.SUBMITTED)
    assert r.status == OrderStatus.SUBMITTED

    r = osm.transition("client-1", OrderStatus.PARTIALLY_FILLED)
    assert r.status == OrderStatus.PARTIALLY_FILLED

    r = osm.transition("client-1", OrderStatus.FILLED)
    assert r.status == OrderStatus.FILLED


def test_cancellation_path(osm):
    """Test cancellation from PENDING and SUBMITTED."""
    r1 = osm.create_order("intent-1", "005930", "client-1")
    r1 = osm.transition("client-1", OrderStatus.CANCELED)
    assert r1.status == OrderStatus.CANCELED

    r2 = osm.create_order("intent-2", "000660", "client-2")
    osm.transition("client-2", OrderStatus.SUBMITTED)
    r2 = osm.transition("client-2", OrderStatus.CANCELED)
    assert r2.status == OrderStatus.CANCELED


# --- Query Methods ---


def test_get_active_orders(osm):
    """get_active_orders should only return non-terminal orders."""
    osm.create_order("intent-1", "005930", "client-1")  # PENDING
    osm.create_order("intent-2", "000660", "client-2")  # PENDING
    osm.transition("client-2", OrderStatus.SUBMITTED)
    osm.transition("client-2", OrderStatus.FILLED)  # Terminal

    active = osm.get_active_orders()
    assert len(active) == 1
    assert active[0].client_order_id == "client-1"


def test_get_orders_by_intent(osm):
    """get_orders_by_intent returns all submissions for a given intent."""
    osm.create_order("intent-1", "005930", "client-1")
    osm.transition("client-1", OrderStatus.REJECTED)
    osm.create_order("intent-1", "005930", "client-2")

    orders = osm.get_orders_by_intent("intent-1")
    assert len(orders) == 2
    assert {o.client_order_id for o in orders} == {"client-1", "client-2"}

    assert osm.get_orders_by_intent("missing-intent") == []


def test_get_order(osm):
    """get_order retrieves by client_order_id or returns None."""
    osm.create_order("intent-1", "005930", "client-1")
    assert osm.get_order("client-1") is not None
    assert osm.get_order("missing") is None


def test_auto_generated_client_order_id(osm):
    """If client_order_id is not provided, a UUID is generated."""
    r = osm.create_order("intent-1", "005930")
    assert r.client_order_id is not None
    assert len(r.client_order_id) > 0
    assert osm.get_order(r.client_order_id) is not None


def test_valid_transitions_coverage():
    """Ensure our VALID_TRANSITIONS matches expected logic."""
    assert OrderStatus.SUBMITTED in VALID_TRANSITIONS[OrderStatus.PENDING]
    assert OrderStatus.FILLED not in VALID_TRANSITIONS[OrderStatus.PENDING]
    assert OrderStatus.FILLED in TERMINAL_STATES
    assert OrderStatus.ERROR in TERMINAL_STATES
