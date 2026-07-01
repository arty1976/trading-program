from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    VirtualOrderSide,
)
from backend.portfolio.kis_virtual_order_simulation_bridge import (
    VirtualOrderSimulationError,
    simulate_virtual_order,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    SimulatedOrderStatus,
    SimulationFillMode,
)
from backend.tests.p7b_fixtures import (
    NOW,
    PAPER_SESSION_ID,
    blocked_decision,
    rejected_decision,
    simulate,
)


def test_only_blocked_decision_accepted():
    result = simulate(fill_mode=SimulationFillMode.FULL)
    assert result.order_status is SimulatedOrderStatus.FILLED
    assert result.submitted is False


def test_rejected_decision_is_blocked():
    with pytest.raises(VirtualOrderSimulationError) as exc:
        simulate_virtual_order(
            rejected_decision(),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode=SimulationFillMode.FULL,
            now=NOW,
        )
    assert "BLOCKED" in str(exc.value)


def _tampered(**overrides):
    payload = blocked_decision().model_dump(mode="python")
    payload.update(overrides)
    return VirtualOrderBoundaryDecision.model_construct(**payload)


@pytest.mark.parametrize(
    "overrides",
    [
        {"reason_codes": ["SUBMISSION_BOUNDARY_CLOSED"]},  # missing ORDER_SUBMISSION_DISABLED
        {"submitted": True},
        {"order_endpoint_called": True},
        {"signing_endpoint_called": True},
        {"cash_order_endpoint_called": True},
        {"oms_submit_attempted": True},
        {"kis_real_order_enabled": True},
    ],
)
def test_unsafe_decision_is_blocked(overrides):
    with pytest.raises(VirtualOrderSimulationError):
        simulate_virtual_order(
            _tampered(**overrides),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode=SimulationFillMode.FULL,
            now=NOW,
        )


def test_buy_full_fill_reduces_cash_and_adds_position():
    result = simulate(side=VirtualOrderSide.BUY, quantity=2, price="1000000")
    assert result.order_status is SimulatedOrderStatus.FILLED
    assert result.filled_quantity == 2
    assert result.ledger.cash_impact_krw < 0
    assert result.ledger.position_delta_quantity == 2


def test_sell_full_fill_increases_cash_and_reduces_position():
    result = simulate(side=VirtualOrderSide.SELL, quantity=2, price="100000")
    assert result.order_status is SimulatedOrderStatus.FILLED
    assert result.ledger.cash_impact_krw > 0
    assert result.ledger.position_delta_quantity == -2


def test_partial_fill():
    result = simulate(side=VirtualOrderSide.SELL, quantity=4, price="100000", fill_mode=SimulationFillMode.PARTIAL)
    assert result.order_status is SimulatedOrderStatus.PARTIALLY_FILLED
    assert result.filled_quantity == 2
    assert result.remaining_quantity == 2
    assert len(result.fills) == 1


def test_cancel_and_expire_have_no_fills():
    cancelled = simulate(fill_mode=SimulationFillMode.CANCEL)
    assert cancelled.order_status is SimulatedOrderStatus.CANCELLED
    assert cancelled.filled_quantity == 0
    assert cancelled.fills == []
    assert cancelled.ledger.cash_impact_krw == Decimal("0")

    expired = simulate(fill_mode=SimulationFillMode.EXPIRE)
    assert expired.order_status is SimulatedOrderStatus.EXPIRED
    assert expired.fills == []


def test_partial_requires_multiple_units():
    with pytest.raises(VirtualOrderSimulationError):
        simulate(side=VirtualOrderSide.SELL, quantity=1, price="100000", fill_mode=SimulationFillMode.PARTIAL)


def test_ledger_fingerprint_matches_replay():
    result = simulate()
    assert result.replay_fingerprint == result.ledger.ledger_fingerprint


def test_deterministic_replay_fingerprint():
    first = simulate()
    second = simulate()
    assert first.output_fingerprint == second.output_fingerprint
    assert first.simulation_id == second.simulation_id


def test_naive_now_rejected():
    with pytest.raises(VirtualOrderSimulationError):
        simulate_virtual_order(
            blocked_decision(),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode=SimulationFillMode.FULL,
            now=datetime(2026, 7, 1, 17, 0),
        )
