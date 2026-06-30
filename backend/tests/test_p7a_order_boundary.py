from __future__ import annotations

from datetime import datetime

import pytest

from backend.portfolio.models import PortfolioStateStatus
from backend.portfolio.kis_virtual_order_boundary import (
    VirtualOrderBoundaryError,
    evaluate_virtual_order_boundary,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryStatus,
    VirtualOrderReasonCode,
    VirtualOrderSide,
)
from backend.tests.p7a_fixtures import NOW, intent, pending_snapshot, snapshot


def _reasons(decision):
    return set(decision.reason_codes)


def test_eligible_intent_is_blocked_not_submitted():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=1, price="1000000"),
        snapshot(),
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.BLOCKED
    assert VirtualOrderReasonCode.ORDER_SUBMISSION_DISABLED.value in decision.reason_codes
    assert decision.submitted is False
    assert decision.order_endpoint_called is False
    assert decision.signing_endpoint_called is False
    assert decision.cash_order_endpoint_called is False
    assert decision.oms_submit_attempted is False


def test_insufficient_cash_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=100, price="1000000"),
        snapshot(),
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.REJECTED
    assert VirtualOrderReasonCode.INSUFFICIENT_CASH.value in decision.reason_codes


def test_position_limit_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=5, price="1000000"),
        snapshot(),
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.REJECTED
    assert VirtualOrderReasonCode.POSITION_LIMIT_EXCEEDED.value in decision.reason_codes


def test_position_unavailable_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.SELL, quantity=200, price="100000"),
        snapshot(),
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.REJECTED
    assert VirtualOrderReasonCode.POSITION_UNAVAILABLE.value in decision.reason_codes


def test_sell_within_holdings_is_blocked():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.SELL, quantity=10, price="100000"),
        snapshot(),
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.BLOCKED


def test_notional_limit_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.SELL, quantity=100, price="1000000"),
        snapshot(),
        now=NOW,
    )
    assert VirtualOrderReasonCode.NOTIONAL_LIMIT_EXCEEDED.value in decision.reason_codes


def test_pending_conflict_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=1, price="1000000"),
        pending_snapshot(),
        now=NOW,
    )
    assert VirtualOrderReasonCode.PENDING_CONFLICT.value in decision.reason_codes


def test_state_not_pass_rejected():
    warn_snapshot = snapshot().model_copy(update={"status": PortfolioStateStatus.WARN})
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=1, price="1000000"),
        warn_snapshot,
        now=NOW,
    )
    assert decision.status is VirtualOrderBoundaryStatus.REJECTED
    assert VirtualOrderReasonCode.STATE_NOT_PASS.value in decision.reason_codes


def test_live_order_flag_rejected():
    decision = evaluate_virtual_order_boundary(
        intent(side=VirtualOrderSide.BUY, quantity=1, price="1000000"),
        snapshot(),
        now=NOW,
        kis_real_order_enabled=True,
    )
    assert decision.status is VirtualOrderBoundaryStatus.REJECTED
    assert VirtualOrderReasonCode.LIVE_ORDER_FLAG_DETECTED.value in decision.reason_codes
    assert decision.kis_real_order_enabled is False  # never recorded as enabled


def test_naive_now_rejected():
    with pytest.raises(VirtualOrderBoundaryError):
        evaluate_virtual_order_boundary(
            intent(), snapshot(), now=datetime(2026, 7, 1, 17, 0)
        )


def test_deterministic():
    first = evaluate_virtual_order_boundary(intent(), snapshot(), now=NOW)
    second = evaluate_virtual_order_boundary(intent(), snapshot(), now=NOW)
    assert first.output_fingerprint == second.output_fingerprint
