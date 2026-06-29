from datetime import timedelta

import pytest

from backend.paper_trading.fill_engine import SimulatedFillError
from backend.paper_trading.ledger_engine import PaperLedgerError
from backend.paper_trading.ledger_models import PaperOrderStatus


def _active_order(engine, result, market, now):
    order = engine.create_order(
        preflight=result.redacted_preflight,
        market=market,
        now=now,
    )
    return engine.activate_order(order.paper_order_id, now=now)


def test_partial_then_full_fill_state_transition(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = _active_order(engine, p6a_result, market, p6a_now)

    first = engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
        max_fill_quantity=10,
    )
    partial = engine.snapshot().orders[0]
    assert first.simulated_fill_id.startswith("SF-")
    assert first.quantity == 10
    assert partial.status is PaperOrderStatus.PARTIALLY_FILLED
    assert partial.remaining_quantity == 18

    second = engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=2),
    )
    completed = engine.snapshot().orders[0]
    assert second.quantity == 18
    assert completed.status is PaperOrderStatus.FILLED
    assert completed.remaining_quantity == 0
    assert completed.filled_quantity == completed.requested_quantity


def test_fixture_available_quantity_caps_partial_fill(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory(available_quantity=3)
    order = _active_order(engine, p6a_result, market, p6a_now)
    fill = engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
    )

    assert fill.quantity == 3
    assert engine.snapshot().orders[0].status is PaperOrderStatus.PARTIALLY_FILLED


def test_partial_order_can_be_cancelled_but_not_filled_afterwards(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = _active_order(engine, p6a_result, market, p6a_now)
    engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
        max_fill_quantity=5,
    )
    cancelled = engine.cancel_order(
        order.paper_order_id,
        now=p6a_now + timedelta(seconds=2),
    )
    assert cancelled.status is PaperOrderStatus.CANCELLED
    assert cancelled.filled_quantity == 5
    with pytest.raises(SimulatedFillError, match="TERMINAL"):
        engine.fill_order(
            order.paper_order_id,
            market=market,
            now=p6a_now + timedelta(seconds=3),
        )


def test_order_expires_only_after_ttl(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = _active_order(engine, p6a_result, market, p6a_now)
    with pytest.raises(PaperLedgerError, match="NOT_EXPIRED"):
        engine.expire_order(
            order.paper_order_id,
            now=p6a_now + timedelta(minutes=4),
        )
    expired = engine.expire_order(
        order.paper_order_id,
        now=p6a_now + timedelta(minutes=5),
    )
    assert expired.status is PaperOrderStatus.EXPIRED


def test_simulated_fill_ids_are_deterministic(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    market = p6a_market_factory()
    ids = []
    for _ in range(2):
        engine = p6a_engine_factory()
        order = _active_order(engine, p6a_result, market, p6a_now)
        fill = engine.fill_order(
            order.paper_order_id,
            market=market,
            now=p6a_now + timedelta(seconds=1),
            max_fill_quantity=7,
        )
        ids.append(fill.simulated_fill_id)
    assert ids[0] == ids[1]


def test_fill_requires_active_order(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    market = p6a_market_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=market,
        now=p6a_now,
    )
    with pytest.raises(SimulatedFillError, match="NOT_ACTIVE"):
        engine.fill_order(
            order.paper_order_id,
            market=market,
            now=p6a_now + timedelta(seconds=1),
        )
