"""P7A virtual order boundary: validate an intent, always block submission.

The boundary validates a :class:`VirtualOrderIntent` against a P5G portfolio
state and risk policy.  A well-formed, eligible intent terminates as BLOCKED
(submission boundary is closed while KIS_REAL_ORDER_ENABLED=false); an
ineligible intent terminates as REJECTED.  Nothing is ever submitted and no
order/hashkey/cash-order/OMS endpoint is contacted.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.models import (
    PortfolioStatePolicy,
    PortfolioStateSnapshot,
    PortfolioStateStatus,
)
from backend.portfolio.kis_virtual_order_models import (
    ORDER_SUBMISSION_DISABLED_CODE,
    VirtualOrderBoundaryDecision,
    VirtualOrderBoundaryStatus,
    VirtualOrderIntent,
    VirtualOrderReasonCode,
    VirtualOrderSide,
    virtual_order_decision_fingerprint,
    virtual_order_intent_fingerprint,
)


class VirtualOrderBoundaryError(RuntimeError):
    """Raised only for unrecoverable misconfiguration before evaluation."""


def evaluate_virtual_order_boundary(
    intent: VirtualOrderIntent,
    portfolio_state: PortfolioStateSnapshot,
    *,
    policy: PortfolioStatePolicy | None = None,
    now: datetime,
    kis_real_order_enabled: bool = False,
) -> VirtualOrderBoundaryDecision:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualOrderBoundaryError("VIRTUAL_ORDER_TIME_NOT_TIMEZONE_AWARE")
    effective_policy = policy or PortfolioStatePolicy()

    reasons = _eligibility_reasons(
        intent=intent,
        portfolio_state=portfolio_state,
        policy=effective_policy,
        kis_real_order_enabled=kis_real_order_enabled,
    )

    if reasons:
        status = VirtualOrderBoundaryStatus.REJECTED
        reason_codes = sorted({code.value for code in reasons})
    else:
        status = VirtualOrderBoundaryStatus.BLOCKED
        reason_codes = [
            VirtualOrderReasonCode.ORDER_SUBMISSION_DISABLED.value,
            VirtualOrderReasonCode.SUBMISSION_BOUNDARY_CLOSED.value,
        ]

    payload = {
        "environment": "virtual",
        "client_intent_ref": intent.client_intent_ref,
        "symbol": intent.symbol,
        "side": intent.side.value,
        "quantity": intent.quantity,
        "limit_price_krw": str(intent.limit_price_krw),
        "intended_notional_krw": str(intent.intended_notional_krw),
        "intent_fingerprint": virtual_order_intent_fingerprint(intent),
        "portfolio_snapshot_id": portfolio_state.snapshot_id,
        "portfolio_output_fingerprint": portfolio_state.output_fingerprint,
        "status": status.value,
        "reason_codes": sorted(set(reason_codes)),
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = virtual_order_decision_fingerprint(payload)
    return VirtualOrderBoundaryDecision(
        decision_id="VOB-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        decided_at=now,
        status=status,
        side=intent.side,
        limit_price_krw=intent.limit_price_krw,
        intended_notional_krw=intent.intended_notional_krw,
        **{
            key: value
            for key, value in payload.items()
            if key
            not in {"status", "side", "limit_price_krw", "intended_notional_krw"}
        },
    )


def _eligibility_reasons(
    *,
    intent: VirtualOrderIntent,
    portfolio_state: PortfolioStateSnapshot,
    policy: PortfolioStatePolicy,
    kis_real_order_enabled: bool,
) -> list[VirtualOrderReasonCode]:
    reasons: list[VirtualOrderReasonCode] = []

    # Defense in depth: P7A never submits, but a live order flag is a hard stop.
    if kis_real_order_enabled:
        reasons.append(VirtualOrderReasonCode.LIVE_ORDER_FLAG_DETECTED)
    if portfolio_state.status is not PortfolioStateStatus.PASS:
        reasons.append(VirtualOrderReasonCode.STATE_NOT_PASS)
        return reasons

    notional = intent.intended_notional_krw
    if notional > policy.max_daily_notional_krw:
        reasons.append(VirtualOrderReasonCode.NOTIONAL_LIMIT_EXCEEDED)

    pending_for_symbol = sum(
        1 for pending in portfolio_state.pending_orders if pending.symbol == intent.symbol
    )
    if pending_for_symbol >= policy.max_pending_per_symbol:
        reasons.append(VirtualOrderReasonCode.PENDING_CONFLICT)

    position = portfolio_state.position_by_symbol.get(intent.symbol)
    total_equity = portfolio_state.cash.total_equity_krw

    if intent.side is VirtualOrderSide.BUY:
        if notional > portfolio_state.cash.available_cash_krw:
            reasons.append(VirtualOrderReasonCode.INSUFFICIENT_CASH)
        existing_value = position.market_value_krw if position else Decimal("0")
        if total_equity > 0:
            resulting_weight = (existing_value + notional) / total_equity
            if resulting_weight > policy.max_position_weight:
                reasons.append(VirtualOrderReasonCode.POSITION_LIMIT_EXCEEDED)
    else:  # SELL
        held_shares = position.held_shares if position else 0
        if intent.quantity > held_shares:
            reasons.append(VirtualOrderReasonCode.POSITION_UNAVAILABLE)

    return reasons
