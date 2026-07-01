"""Deterministic builders shared by P7B order simulation tests."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from backend.portfolio.kis_virtual_order_boundary import (
    evaluate_virtual_order_boundary,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    VirtualOrderSide,
)
from backend.portfolio.kis_virtual_order_simulation_bridge import simulate_virtual_order
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
    SimulationFillMode,
)
from backend.tests.p7a_fixtures import intent, snapshot


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 7, 1, 17, 0, tzinfo=KST)
PAPER_SESSION_ID = "PS-" + "a" * 24


def blocked_decision(
    *,
    side: VirtualOrderSide = VirtualOrderSide.BUY,
    quantity: int = 2,
    price: str = "1000000",
) -> VirtualOrderBoundaryDecision:
    decision = evaluate_virtual_order_boundary(
        intent(side=side, quantity=quantity, price=price), snapshot(), now=NOW
    )
    assert decision.status.value == "BLOCKED", decision.reason_codes
    return decision


def rejected_decision() -> VirtualOrderBoundaryDecision:
    return evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=100, price="1000000"),
        snapshot(),
        now=NOW,
    )


def simulate(
    decision: VirtualOrderBoundaryDecision | None = None,
    *,
    fill_mode: SimulationFillMode = SimulationFillMode.FULL,
    side: VirtualOrderSide = VirtualOrderSide.BUY,
    quantity: int = 2,
    price: str = "1000000",
) -> KisVirtualOrderSimulationResult:
    item = decision or blocked_decision(side=side, quantity=quantity, price=price)
    return simulate_virtual_order(
        item,
        paper_session_id=PAPER_SESSION_ID,
        fill_mode=fill_mode,
        now=NOW,
    )


def result() -> KisVirtualOrderSimulationResult:
    return simulate()
