"""P6F multi-day metrics aggregation and fail-closed promotion gate."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

from backend.paper_trading.replay_batch_models import (
    PaperReplayBatchMetrics,
    PaperReplayDayResult,
    PromotionDecision,
    PromotionPolicy,
    PromotionStatus,
    ReplayDayStatus,
    promotion_decision_fingerprint,
    promotion_policy_fingerprint,
    replay_batch_metrics_fingerprint,
)


RATE_QUANTUM = Decimal("0.00000001")
MONEY_QUANTUM = Decimal("0.01")


class PaperPromotionGateError(RuntimeError):
    """Raised when P6F inputs cannot be evaluated safely."""


def calculate_replay_batch_metrics(
    days: list[PaperReplayDayResult],
) -> PaperReplayBatchMetrics:
    if len(days) < 2:
        raise PaperPromotionGateError("REPLAY_BATCH_REQUIRES_MULTIPLE_DAYS")

    trade_days = [item for item in days if item.status is ReplayDayStatus.PASS]
    no_trade_count = sum(item.status is ReplayDayStatus.NO_TRADE for item in days)
    failure_count = sum(item.status is ReplayDayStatus.FAIL for item in days)
    skipped_count = sum(item.status is ReplayDayStatus.SKIPPED for item in days)

    opening = sum(
        (item.metrics.opening_equity_krw for item in trade_days if item.metrics),
        Decimal("0"),
    )
    closing = sum(
        (item.metrics.closing_equity_krw for item in trade_days if item.metrics),
        Decimal("0"),
    )
    net_pnl = sum(
        (item.metrics.net_pnl_krw for item in trade_days if item.metrics),
        Decimal("0"),
    )
    total_cost = sum(
        (item.metrics.total_cost_krw for item in trade_days if item.metrics),
        Decimal("0"),
    )
    slippage = sum(
        (item.metrics.slippage_cost_krw for item in trade_days if item.metrics),
        Decimal("0"),
    )
    turnover = sum(
        (item.metrics.turnover_rate for item in trade_days if item.metrics),
        Decimal("0"),
    )
    risk_blocks = sum(
        (item.metrics.risk_guard_block_count for item in trade_days if item.metrics),
        0,
    )

    equity_index = Decimal("1")
    peak = Decimal("1")
    max_drawdown = Decimal("0")
    for item in trade_days:
        assert item.metrics is not None
        equity_index *= Decimal("1") + item.metrics.total_return_rate
        peak = max(peak, equity_index)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity_index) / peak)
        max_drawdown = max(max_drawdown, item.metrics.drawdown_rate)

    payload = {
        "scheduled_day_count": len(days),
        "trade_session_count": len(trade_days),
        "no_trade_day_count": no_trade_count,
        "failure_day_count": failure_count,
        "skipped_day_count": skipped_count,
        "total_opening_equity_krw": _money(opening),
        "total_closing_equity_krw": _money(closing),
        "total_net_pnl_krw": _money(net_pnl),
        "compounded_return_rate": _rate(equity_index - Decimal("1")),
        "max_drawdown_rate": _rate(max_drawdown),
        "aggregate_turnover_rate": _rate(turnover),
        "total_cost_krw": _money(total_cost),
        "total_slippage_cost_krw": _money(slippage),
        "cost_rate": _rate(total_cost / opening) if opening else Decimal("0"),
        "slippage_rate": _rate(slippage / opening) if opening else Decimal("0"),
        "risk_guard_block_count": risk_blocks,
        "no_trade_ratio": _rate(Decimal(no_trade_count) / Decimal(len(days))),
    }
    output_fingerprint = replay_batch_metrics_fingerprint(payload)
    return PaperReplayBatchMetrics(
        output_fingerprint=output_fingerprint,
        **payload,
    )


def evaluate_promotion(
    *,
    days: list[PaperReplayDayResult],
    metrics: PaperReplayBatchMetrics,
    policy: PromotionPolicy,
    now: datetime,
) -> PromotionDecision:
    if now.tzinfo is None or now.utcoffset() is None:
        raise PaperPromotionGateError("PROMOTION_GATE_TIME_NOT_TIMEZONE_AWARE")
    if metrics.scheduled_day_count != len(days):
        raise PaperPromotionGateError("PROMOTION_GATE_DAY_COUNT_MISMATCH")

    reasons: list[str] = []
    if any(item.network_calls != 0 for item in days):
        reasons.append("EXTERNAL_NETWORK_CALL_DETECTED")
    if any(item.oms_submit_attempted for item in days):
        reasons.append("OMS_SUBMIT_ATTEMPT_DETECTED")
    if any(item.contains_broker_identifiers for item in days):
        reasons.append("BROKER_IDENTIFIER_DETECTED")
    if metrics.failure_day_count:
        reasons.append("FAILURE_DAY_PRESENT")
    if metrics.skipped_day_count:
        reasons.append("DOWNSTREAM_DAY_SKIPPED")
    if metrics.trade_session_count < policy.min_trade_sessions:
        reasons.append("INSUFFICIENT_TRADE_SESSIONS")
    if metrics.compounded_return_rate < policy.min_total_return_rate:
        reasons.append("TOTAL_RETURN_BELOW_MINIMUM")
    if metrics.max_drawdown_rate > policy.max_drawdown_rate:
        reasons.append("DRAWDOWN_LIMIT_EXCEEDED")
    if metrics.aggregate_turnover_rate > policy.max_turnover_rate:
        reasons.append("TURNOVER_LIMIT_EXCEEDED")
    if metrics.cost_rate > policy.max_cost_rate:
        reasons.append("COST_RATE_LIMIT_EXCEEDED")
    if metrics.slippage_rate > policy.max_slippage_rate:
        reasons.append("SLIPPAGE_RATE_LIMIT_EXCEEDED")
    if metrics.risk_guard_block_count > policy.max_risk_guard_blocks:
        reasons.append("RISK_BLOCK_LIMIT_EXCEEDED")
    if metrics.no_trade_ratio > policy.max_no_trade_ratio:
        reasons.append("NO_TRADE_RATIO_LIMIT_EXCEEDED")

    pass_days = [item for item in days if item.status is ReplayDayStatus.PASS]
    if policy.require_reconciliation_pass and any(
        not item.reconciliation_pass for item in pass_days
    ):
        reasons.append("RECONCILIATION_NOT_PASS")
    if policy.require_replay_match and any(
        not item.replay_fingerprints_match for item in pass_days
    ):
        reasons.append("REPLAY_FINGERPRINT_MISMATCH")

    status = PromotionStatus.FAIL if reasons else PromotionStatus.PASS
    if status is PromotionStatus.PASS:
        reasons = ["PROMOTION_GATE_PASS"]
    payload = {
        "status": status,
        "evaluated_at": now,
        "reason_codes": sorted(set(reasons)),
        "metrics_fingerprint": metrics.output_fingerprint,
        "policy_fingerprint": promotion_policy_fingerprint(policy),
        "promotion_target": "PAPER_TRADING_ONLY",
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
        "network_calls": 0,
        "oms_submit_attempted": False,
    }
    output_fingerprint = promotion_decision_fingerprint(payload)
    return PromotionDecision(
        decision_id="PPG-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _rate(value: Decimal) -> Decimal:
    return Decimal(value).quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP)
