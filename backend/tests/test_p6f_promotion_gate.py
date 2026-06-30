from __future__ import annotations

from datetime import date
from decimal import Decimal

from backend.paper_trading.promotion_gate import (
    calculate_replay_batch_metrics,
    evaluate_promotion,
)
from backend.paper_trading.replay_batch_models import (
    PromotionPolicy,
    PromotionStatus,
)
from backend.tests.p6f_fixtures import NOW, fail_day, no_trade_day, pass_day


def test_promotion_passes_safe_trade_and_no_trade_mix():
    days = [
        pass_day(date(2026, 6, 22)),
        no_trade_day(date(2026, 6, 23)),
        pass_day(date(2026, 6, 24)),
    ]
    metrics = calculate_replay_batch_metrics(days)
    decision = evaluate_promotion(
        days=days,
        metrics=metrics,
        policy=PromotionPolicy(),
        now=NOW,
    )
    assert decision.status is PromotionStatus.PASS
    assert decision.reason_codes == ["PROMOTION_GATE_PASS"]
    assert decision.promotion_target == "PAPER_TRADING_ONLY"
    assert decision.live_auto_enabled is False


def test_failure_day_fails_promotion():
    days = [
        pass_day(date(2026, 6, 22)),
        fail_day(date(2026, 6, 23)),
        no_trade_day(date(2026, 6, 24)),
    ]
    metrics = calculate_replay_batch_metrics(days)
    decision = evaluate_promotion(
        days=days,
        metrics=metrics,
        policy=PromotionPolicy(min_trade_sessions=1),
        now=NOW,
    )
    assert decision.status is PromotionStatus.FAIL
    assert "FAILURE_DAY_PRESENT" in decision.reason_codes


def test_drawdown_turnover_cost_and_slippage_thresholds_fail_closed():
    days = [
        pass_day(
            date(2026, 6, 22),
            pnl=Decimal("-20000000"),
            drawdown=Decimal("0.20"),
            turnover=Decimal("3"),
            cost=Decimal("5000000"),
            slippage=Decimal("3000000"),
        ),
        pass_day(date(2026, 6, 23)),
    ]
    metrics = calculate_replay_batch_metrics(days)
    decision = evaluate_promotion(
        days=days,
        metrics=metrics,
        policy=PromotionPolicy(),
        now=NOW,
    )
    assert decision.status is PromotionStatus.FAIL
    assert {
        "DRAWDOWN_LIMIT_EXCEEDED",
        "TURNOVER_LIMIT_EXCEEDED",
        "COST_RATE_LIMIT_EXCEEDED",
        "SLIPPAGE_RATE_LIMIT_EXCEEDED",
    } <= set(decision.reason_codes)


def test_no_trade_ratio_and_risk_blocks_are_gated():
    days = [
        pass_day(date(2026, 6, 22), risk_blocks=11),
        no_trade_day(date(2026, 6, 23)),
        no_trade_day(date(2026, 6, 24)),
    ]
    metrics = calculate_replay_batch_metrics(days)
    decision = evaluate_promotion(
        days=days,
        metrics=metrics,
        policy=PromotionPolicy(min_trade_sessions=1),
        now=NOW,
    )
    assert "NO_TRADE_RATIO_LIMIT_EXCEEDED" in decision.reason_codes
    assert "RISK_BLOCK_LIMIT_EXCEEDED" in decision.reason_codes


def test_compounded_return_and_counts_are_deterministic():
    days = [
        pass_day(date(2026, 6, 22), pnl=Decimal("1000000")),
        no_trade_day(date(2026, 6, 23)),
        pass_day(date(2026, 6, 24), pnl=Decimal("1000000")),
    ]
    first = calculate_replay_batch_metrics(days)
    second = calculate_replay_batch_metrics(days)
    assert first.output_fingerprint == second.output_fingerprint
    assert first.trade_session_count == 2
    assert first.no_trade_day_count == 1
    assert first.compounded_return_rate == Decimal("0.02010000")
