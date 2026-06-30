"""Deterministic builders shared by P7A virtual order boundary tests."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.portfolio.models import PortfolioStateSnapshot
from backend.portfolio.kis_virtual_order_boundary import (
    evaluate_virtual_order_boundary,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    VirtualOrderIntent,
    VirtualOrderSide,
)
from backend.tests.p6i_fixtures import NOW as STATE_NOW, build_snapshot, kis_readout


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 7, 1, 17, 0, tzinfo=KST)


def snapshot() -> PortfolioStateSnapshot:
    # 005930: held 100, market value 12,000,000 (weight 0.12); cash available
    # 40,000,000; total equity 100,000,000; no pending orders.
    return build_snapshot()


def pending_snapshot() -> PortfolioStateSnapshot:
    readout = kis_readout(
        pending_orders=[
            {
                "client_intent_ref": "existing-1",
                "symbol": "005930",
                "side": "BUY",
                "remaining_shares": 1,
                "status": "PENDING",
                "created_at": STATE_NOW.isoformat(),
            }
        ]
    )
    return build_snapshot(readout)


def intent(
    *,
    side: VirtualOrderSide = VirtualOrderSide.BUY,
    quantity: int = 1,
    price: str = "1000000",
    symbol: str = "005930",
    ref: str = "intent-1",
) -> VirtualOrderIntent:
    price_dec = Decimal(price)
    return VirtualOrderIntent(
        client_intent_ref=ref,
        symbol=symbol,
        side=side,
        quantity=quantity,
        limit_price_krw=price_dec,
        intended_notional_krw=price_dec * quantity,
    )


def decision(**kwargs) -> VirtualOrderBoundaryDecision:
    return evaluate_virtual_order_boundary(intent(**kwargs), snapshot(), now=NOW)
