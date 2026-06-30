from __future__ import annotations

from datetime import datetime

import pytest

from backend.utils.exceptions import (
    APIConnectionError,
    AuthenticationError,
    KISRateLimitError,
    KISResponseError,
)
from backend.portfolio.kis_virtual_actual_smoke_models import (
    ActualSmokeFailureReason,
    ActualSmokeStatus,
)
from backend.portfolio.kis_virtual_actual_smoke_runner import (
    KisVirtualActualSmokeError,
    build_recordable_smoke_result,
    run_actual_kis_virtual_readonly_smoke,
)
from backend.tests.p6j_fixtures import (
    APPROVED_SMOKE_ID,
    DECISION_ID,
    NOW,
    PACK_ID,
    FakeReadOnlySource,
    run_actual,
)


def test_not_confirmed_makes_no_contact():
    source = FakeReadOnlySource()
    result = run_actual(query_source=source, approved=True, confirmed=False)
    assert result.status is ActualSmokeStatus.FAILED
    assert result.failure_reason is ActualSmokeFailureReason.NOT_CONFIRMED
    assert result.contacted_kis is False
    assert result.network_calls == 0
    assert source.reads == 0


def test_not_approved_makes_no_contact():
    source = FakeReadOnlySource()
    result = run_actual(query_source=source, approved=False, confirmed=True)
    assert result.failure_reason is ActualSmokeFailureReason.APPROVAL_NOT_GRANTED
    assert result.contacted_kis is False
    assert source.reads == 0


def test_pass_reads_only_and_records_safe_counts():
    source = FakeReadOnlySource(
        positions=[{"symbol": "005930", "held_shares": 10}],
        open_orders=[{"status": "SUBMITTED"}],
    )
    result = run_actual(query_source=source, approved=True, confirmed=True)
    assert result.status is ActualSmokeStatus.PASS
    assert source.reads == 2
    assert result.network_calls == 2
    assert result.position_count == 1
    assert result.open_order_count == 1
    assert result.order_endpoint_called is False
    assert result.signing_endpoint_called is False
    assert result.cash_order_endpoint_called is False


@pytest.mark.parametrize(
    "exc, reason",
    [
        (KISRateLimitError("429"), ActualSmokeFailureReason.RATE_LIMITED),
        (AuthenticationError("bad token"), ActualSmokeFailureReason.AUTH_FAILED),
        (KISResponseError("market closed (휴장)"), ActualSmokeFailureReason.MARKET_CLOSED),
        (KISResponseError("garbled output1"), ActualSmokeFailureReason.KIS_RESPONSE_ERROR),
        (APIConnectionError("connection reset"), ActualSmokeFailureReason.NETWORK_ERROR),
        (RuntimeError("boom"), ActualSmokeFailureReason.UNEXPECTED),
    ],
)
def test_failures_are_safe_failure_evidence(exc, reason):
    source = FakeReadOnlySource(raise_on_positions=exc)
    result = run_actual(query_source=source, approved=True, confirmed=True)
    assert result.status is ActualSmokeStatus.FAILED
    assert result.failure_reason is reason
    assert result.contacted_kis is True
    assert result.network_calls >= 1
    assert result.position_count == 0
    assert result.open_order_count == 0


def test_empty_balance_is_safe_failure_evidence():
    source = FakeReadOnlySource(positions=[], open_orders=[])
    result = run_actual(query_source=source, approved=True, confirmed=True)
    assert result.status is ActualSmokeStatus.FAILED
    assert result.failure_reason is ActualSmokeFailureReason.EMPTY_BALANCE
    assert source.reads == 2


def test_naive_now_is_rejected():
    with pytest.raises(KisVirtualActualSmokeError):
        import asyncio

        asyncio.run(
            run_actual_kis_virtual_readonly_smoke(
                query_source=FakeReadOnlySource(),
                approved=True,
                confirmed=True,
                approved_smoke_result_id=APPROVED_SMOKE_ID,
                readiness_pack_id=PACK_ID,
                readiness_decision_id=DECISION_ID,
                operator_name="alice",
                now=datetime(2026, 6, 30, 17, 0),
            )
        )


def test_recordable_result_minted_for_pass():
    result = run_actual(query_source=FakeReadOnlySource(), approved=True, confirmed=True)
    recordable = build_recordable_smoke_result(result, now=NOW)
    assert recordable.mode.value == "REAL"
    assert recordable.network_calls == result.network_calls
    assert recordable.position_count == result.position_count
    assert recordable.portfolio_state_status is None


def test_recordable_rejected_for_failure():
    result = run_actual(query_source=FakeReadOnlySource(), approved=False, confirmed=True)
    with pytest.raises(KisVirtualActualSmokeError):
        build_recordable_smoke_result(result, now=NOW)


def test_deterministic():
    first = run_actual(query_source=FakeReadOnlySource(), approved=True, confirmed=True)
    second = run_actual(query_source=FakeReadOnlySource(), approved=True, confirmed=True)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.attempt_id == second.attempt_id
