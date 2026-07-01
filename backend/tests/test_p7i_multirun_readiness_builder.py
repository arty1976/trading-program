from __future__ import annotations

from decimal import Decimal

import pytest

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    VirtualMultirunReadinessBuildError,
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    MultirunReadinessPolicy,
    MultirunReadinessStatus,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.tests.p7i_fixtures import P7I_NOW, readiness_input, ready_inputs


def test_three_ready_runs_are_review_ready_with_required_metrics():
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    metrics = evidence.metrics
    assert evidence.status is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
    assert metrics.run_count == 3
    assert metrics.session_count == 3
    assert metrics.strategy_count == 2
    assert metrics.batch_count == 3
    assert metrics.total_executed_items == 6
    assert metrics.total_failed_items == 0
    assert metrics.total_skipped_items == 0
    assert metrics.gross_notional_krw == Decimal("3000003")
    assert metrics.estimated_cost_krw == Decimal("453")
    assert metrics.estimated_tax_krw == Decimal("3003")
    assert metrics.estimated_slippage_krw == Decimal("1503")
    assert metrics.symbol_count == 4
    assert metrics.positive_cash_impact_count == 2
    assert metrics.negative_cash_impact_count == 1
    assert metrics.replay_parity_rate == 1
    assert metrics.failure_rate == 0
    assert metrics.rollback_rate == 0


def test_one_ready_run_is_not_ready():
    evidence = build_multirun_readiness([readiness_input(0)], now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.NOT_READY
    assert "P7I_MIN_READY_RUNS_NOT_MET" in evidence.reason_codes


def test_fail_promotion_included_is_fail():
    values = ready_inputs(2) + [
        readiness_input(3, status=PaperRunPromotionStatus.FAIL)
    ]
    evidence = build_multirun_readiness(values, now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.FAIL
    assert evidence.metrics.ineligible_promotion_count == 1


def test_failed_or_skipped_items_are_fail():
    values = ready_inputs(2) + [
        readiness_input(
            3,
            status=PaperRunPromotionStatus.FAIL,
            failed_count=1,
            skipped_count=1,
        )
    ]
    evidence = build_multirun_readiness(values, now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.FAIL
    assert evidence.metrics.total_failed_items == 1
    assert evidence.metrics.total_skipped_items == 1


def test_rollback_run_is_not_ready():
    values = ready_inputs(2) + [readiness_input(3, rollback_count=1)]
    evidence = build_multirun_readiness(values, now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.NOT_READY
    assert evidence.metrics.rollback_rate > 0


def test_excessive_single_run_loss_is_not_ready():
    values = ready_inputs(2) + [readiness_input(3, pnl_proxy_krw="-2000000")]
    evidence = build_multirun_readiness(values, now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.NOT_READY
    assert "P7I_MAX_SINGLE_RUN_LOSS_EXCEEDED" in evidence.reason_codes


def test_catastrophic_cumulative_proxy_is_not_ready():
    policy = MultirunReadinessPolicy(
        min_cumulative_pnl_proxy_krw=Decimal("-100000")
    )
    values = [readiness_input(index, pnl_proxy_krw="-50000") for index in range(3)]
    evidence = build_multirun_readiness(values, policy=policy, now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.NOT_READY
    assert "P7I_CUMULATIVE_PNL_PROXY_TOO_NEGATIVE" in evidence.reason_codes


def test_aggregate_fingerprint_is_deterministic_across_order_and_time():
    values = ready_inputs()
    first = build_multirun_readiness(values, now=P7I_NOW)
    second = build_multirun_readiness(
        list(reversed(values)),
        now=P7I_NOW.replace(hour=P7I_NOW.hour + 1),
    )
    assert first.output_fingerprint == second.output_fingerprint
    assert first.readiness_id == second.readiness_id


def test_duplicate_paper_run_fails_closed():
    value = readiness_input(0)
    with pytest.raises(VirtualMultirunReadinessBuildError, match="DUPLICATE"):
        build_multirun_readiness([value, value], now=P7I_NOW)
