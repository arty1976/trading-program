from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from backend.paper_trading.performance_metrics import (
    PaperPerformanceMetricError,
    calculate_paper_performance_metrics,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine


def test_metrics_calculate_cash_pnl_return_turnover_and_fill(p6c_bundle):
    ledger = p6c_bundle["ledger"]
    pnl = p6c_bundle["pnl"]
    metrics = calculate_paper_performance_metrics(ledger=ledger, pnl=pnl)

    assert metrics.opening_cash_krw == Decimal("100000000.00")
    assert metrics.closing_cash_krw == Decimal("99289538.45")
    assert metrics.closing_position_value_krw == Decimal("710000.00")
    assert metrics.closing_equity_krw == Decimal("99999538.45")
    assert metrics.net_pnl_krw == Decimal("-461.55")
    assert metrics.total_return_rate == Decimal("-0.00000462")
    assert metrics.drawdown_rate == Decimal("0.00000462")
    assert metrics.gross_traded_notional_krw == sum(
        fill.gross_notional_krw for fill in ledger.fills
    )
    assert metrics.turnover_rate > 0
    assert metrics.requested_quantity == 28
    assert metrics.filled_quantity == 10
    assert metrics.fill_ratio == Decimal("0.35714286")
    assert metrics.risk_guard_block_count == 0


def test_metrics_costs_reconcile(p6c_bundle):
    metrics = calculate_paper_performance_metrics(
        ledger=p6c_bundle["ledger"],
        pnl=p6c_bundle["pnl"],
    )
    assert metrics.total_cost_krw == (
        metrics.commission_krw
        + metrics.transaction_tax_krw
        + metrics.slippage_cost_krw
    )
    assert metrics.gross_pnl_before_costs_krw == (
        metrics.net_pnl_krw + metrics.total_cost_krw
    )


def test_empty_session_has_zero_activity_ratios(
    p6a_engine_factory,
    p6a_now,
):
    ledger = p6a_engine_factory().snapshot()
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=1),
    )
    metrics = calculate_paper_performance_metrics(ledger=ledger, pnl=pnl)
    assert metrics.order_count == 0
    assert metrics.fill_ratio == 0
    assert metrics.cancel_expire_ratio == 0
    assert metrics.turnover_rate == 0


def test_cancelled_order_ratio_is_counted(
    p6a_engine_factory,
    p6a_market_factory,
    p6a_result,
    p6a_now,
):
    engine = p6a_engine_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=p6a_market_factory(),
        now=p6a_now,
    )
    engine.activate_order(order.paper_order_id, now=p6a_now)
    engine.cancel_order(order.paper_order_id, now=p6a_now + timedelta(seconds=1))
    ledger = engine.snapshot()
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
    )
    metrics = calculate_paper_performance_metrics(ledger=ledger, pnl=pnl)
    assert metrics.cancelled_order_count == 1
    assert metrics.cancel_expire_ratio == Decimal("1.00000000")
    assert metrics.fill_ratio == 0


def test_risk_guard_block_reason_is_counted(p6c_bundle):
    source_order = p6c_bundle["ledger"].orders[0]
    blocked_order = source_order.model_copy(
        update={
            "reason_codes": sorted(
                set(source_order.reason_codes) | {"RISK_GUARD_FAIL"}
            )
        }
    )
    ledger = p6c_bundle["ledger"].model_construct(
        **{
            **p6c_bundle["ledger"].__dict__,
            "orders": [blocked_order],
        }
    )
    metrics = calculate_paper_performance_metrics(
        ledger=ledger,
        pnl=p6c_bundle["pnl"],
    )
    assert metrics.risk_guard_block_count == 1


def test_pnl_lineage_mismatch_is_blocked(p6c_bundle):
    pnl = p6c_bundle["pnl"].model_construct(
        **{
            **p6c_bundle["pnl"].__dict__,
            "ledger_output_fingerprint": "0" * 64,
        }
    )
    with pytest.raises(PaperPerformanceMetricError, match="LINEAGE_MISMATCH"):
        calculate_paper_performance_metrics(
            ledger=p6c_bundle["ledger"],
            pnl=pnl,
        )
