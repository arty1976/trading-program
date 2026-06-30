from __future__ import annotations

import asyncio
from datetime import datetime

import pytest

from backend.portfolio.kis_virtual_readonly_smoke import (
    KisVirtualReadonlySmokeError,
    run_kis_virtual_readonly_smoke,
)
from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadonlyStatus,
    KisVirtualSmokeMode,
)
from backend.tests.p6h_fixtures import AS_OF, NOW, kis_readout, ready_decision, review_decision


def _run(**kwargs):
    return asyncio.run(run_kis_virtual_readonly_smoke(**kwargs))


class _FakeReadOnlySource:
    """Read-only source that fails the test if an order/hashkey path is used."""

    environment = "virtual"

    def __init__(self, positions, open_orders):
        self._positions = positions
        self._open_orders = open_orders
        self.reads = 0

    async def read_positions(self):
        self.reads += 1
        return self._positions

    async def read_open_orders(self):
        self.reads += 1
        return self._open_orders

    async def submit_order(self, *args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("smoke runner must never submit orders")

    async def get_hashkey(self, *args, **kwargs):  # pragma: no cover - must never run
        raise AssertionError("smoke runner must never request a hashkey")


def test_fixture_pass_uses_no_network():
    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        fixture_readout=kis_readout(),
    )
    assert result.status is KisVirtualReadonlyStatus.PASS
    assert result.mode is KisVirtualSmokeMode.FIXTURE
    assert result.network_calls == 0
    assert result.position_count == 1
    assert result.portfolio_state_status is not None


def test_blocked_when_readiness_not_ready_makes_no_contact():
    source = _FakeReadOnlySource([{"symbol": "005930", "held_shares": 1}], [])
    result = _run(
        readiness=review_decision(),
        now=NOW,
        as_of_date=AS_OF,
        fixture_readout=kis_readout(),
        query_source=source,
        confirm_real_smoke=True,
    )
    assert result.status is KisVirtualReadonlyStatus.BLOCKED
    assert "READINESS_NOT_PASS" in result.reason_codes
    assert result.network_calls == 0
    assert source.reads == 0  # readiness gate prevented any KIS contact


def test_real_smoke_reads_only_and_emits_safe_counts():
    source = _FakeReadOnlySource(
        [{"symbol": "005930", "held_shares": 10}, {"symbol": "000660", "held_shares": 5}],
        [{"status": "SUBMITTED"}],
    )
    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        query_source=source,
        confirm_real_smoke=True,
    )
    assert result.status is KisVirtualReadonlyStatus.PASS
    assert result.mode is KisVirtualSmokeMode.REAL
    assert result.network_calls == 2
    assert source.reads == 2
    assert result.position_count == 2
    assert result.pending_order_count == 1
    assert result.portfolio_state_status is None
    assert result.portfolio_state_fingerprint is None
    assert result.order_endpoint_called is False
    assert result.signing_endpoint_called is False


def test_real_smoke_without_source_fails_closed():
    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        confirm_real_smoke=True,
    )
    assert result.status is KisVirtualReadonlyStatus.FAIL
    assert "REAL_SMOKE_SOURCE_MISSING" in result.reason_codes


def test_real_smoke_rejects_non_virtual_source():
    source = _FakeReadOnlySource([], [])
    source.environment = "real"
    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        query_source=source,
        confirm_real_smoke=True,
    )
    assert result.status is KisVirtualReadonlyStatus.FAIL
    assert "ENVIRONMENT_NOT_VIRTUAL" in result.reason_codes
    assert source.reads == 0


def test_real_smoke_read_failure_is_fail_closed():
    class _Boom:
        environment = "virtual"

        async def read_positions(self):
            raise RuntimeError("network down")

        async def read_open_orders(self):  # pragma: no cover
            return []

    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        query_source=_Boom(),
        confirm_real_smoke=True,
    )
    assert result.status is KisVirtualReadonlyStatus.FAIL
    assert "REAL_SMOKE_FAILED" in result.reason_codes


def test_fixture_failure_maps_reason():
    result = _run(
        readiness=ready_decision(),
        now=NOW,
        as_of_date=AS_OF,
        fixture_readout=kis_readout(positions=[{"symbol": "12345", "name": "x", "held_shares": 1, "market_value_krw": "1"}]),
    )
    assert result.status is KisVirtualReadonlyStatus.FAIL
    assert "SCHEMA_MISMATCH" in result.reason_codes


def test_naive_now_is_rejected():
    with pytest.raises(KisVirtualReadonlySmokeError):
        _run(
            readiness=ready_decision(),
            now=datetime(2026, 6, 30, 17, 0),
            as_of_date=AS_OF,
            fixture_readout=kis_readout(),
        )


def test_smoke_is_deterministic():
    first = _run(readiness=ready_decision(), now=NOW, as_of_date=AS_OF, fixture_readout=kis_readout())
    second = _run(readiness=ready_decision(), now=NOW, as_of_date=AS_OF, fixture_readout=kis_readout())
    assert first.output_fingerprint == second.output_fingerprint
    assert first.result_id == second.result_id
