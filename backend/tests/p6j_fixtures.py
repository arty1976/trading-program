"""Deterministic builders and fake KIS sources shared by P6J unit tests."""

from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.portfolio.kis_virtual_actual_smoke_models import KisVirtualActualSmokeResult
from backend.portfolio.kis_virtual_actual_smoke_runner import (
    run_actual_kis_virtual_readonly_smoke,
)


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 30, 17, 0, tzinfo=KST)
PACK_ID = "PEP-" + "a" * 24
DECISION_ID = "PVR-" + "b" * 24
APPROVED_SMOKE_ID = "KVS-" + "c" * 24


class FakeReadOnlySource:
    """Read-only KIS source; any order/hashkey/cash call fails the test."""

    environment = "virtual"

    def __init__(self, positions=None, open_orders=None, *, raise_on_positions=None):
        self._positions = positions if positions is not None else [
            {"symbol": "005930", "held_shares": 10}
        ]
        self._open_orders = open_orders if open_orders is not None else [
            {"status": "SUBMITTED"}
        ]
        self._raise = raise_on_positions
        self.reads = 0

    async def read_positions(self):
        self.reads += 1
        if self._raise is not None:
            raise self._raise
        return self._positions

    async def read_open_orders(self):
        self.reads += 1
        return self._open_orders

    async def submit_order(self, *args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("actual smoke must never submit an order")

    async def get_hashkey(self, *args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("actual smoke must never request a hashkey")

    async def submit_cash_order(self, *args, **kwargs):  # pragma: no cover
        raise AssertionError("actual smoke must never call a cash-order endpoint")


def run_actual(
    *,
    query_source,
    approved: bool,
    confirmed: bool,
    operator_name: str = "alice",
) -> KisVirtualActualSmokeResult:
    return asyncio.run(
        run_actual_kis_virtual_readonly_smoke(
            query_source=query_source,
            approved=approved,
            confirmed=confirmed,
            approved_smoke_result_id=APPROVED_SMOKE_ID,
            readiness_pack_id=PACK_ID,
            readiness_decision_id=DECISION_ID,
            operator_name=operator_name,
            now=NOW,
        )
    )


def pass_result() -> KisVirtualActualSmokeResult:
    return run_actual(query_source=FakeReadOnlySource(), approved=True, confirmed=True)
