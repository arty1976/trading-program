"""Deterministic builders, fake settings, and fake sources for P6K tests."""

from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from backend.portfolio.kis_virtual_execution_models import KisVirtualExecutionResult
from backend.portfolio.kis_virtual_execution_runner import (
    run_one_time_readonly_execution,
)


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 30, 17, 0, tzinfo=KST)
SMOKE_ID = "KVS-" + "c" * 24
PACK_ID = "PEP-" + "a" * 24
DECISION_ID = "PVR-" + "b" * 24


def valid_settings(**overrides):
    base = dict(
        TRADING_MODE="kis_virtual",
        KIS_ENV="virtual",
        LIVE_AUTO_ENABLED=False,
        KIS_REAL_ORDER_ENABLED=False,
        KIS_APP_KEY="app-key",
        KIS_APP_SECRET="app-secret",
        KIS_ACCOUNT_NO="account",
    )
    base.update(overrides)
    return SimpleNamespace(**base)


class FakeReadOnlySource:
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

    async def submit_order(self, *a, **k):  # pragma: no cover - must never run
        raise AssertionError("execution must never submit an order")

    async def get_hashkey(self, *a, **k):  # pragma: no cover - must never run
        raise AssertionError("execution must never request a hashkey")


class CountingBuilder:
    """Tracks whether the source builder was invoked."""

    def __init__(self, source=None):
        self.source = source if source is not None else FakeReadOnlySource()
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.source


async def _record(_p6j):
    return "KVS-" + "d" * 24


def run_execution(
    *,
    settings=None,
    build_source=None,
    approved=True,
    confirmed=True,
    allow_repeat=False,
    reason="",
    existing_pass_exists=False,
    record_pass=_record,
    operator_name="alice",
) -> KisVirtualExecutionResult:
    return asyncio.run(
        run_one_time_readonly_execution(
            settings=settings or valid_settings(),
            build_source=build_source or CountingBuilder(),
            approved=approved,
            confirmed=confirmed,
            allow_repeat=allow_repeat,
            reason=reason,
            existing_pass_exists=existing_pass_exists,
            smoke_result_id=SMOKE_ID,
            readiness_pack_id=PACK_ID,
            readiness_decision_id=DECISION_ID,
            operator_name=operator_name,
            now=NOW,
            record_pass=record_pass,
        )
    )


def pass_result() -> KisVirtualExecutionResult:
    return run_execution()
