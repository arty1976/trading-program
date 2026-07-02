from __future__ import annotations

import pytest

from backend.backtest.engine import BacktestEngine, BacktestInputs
from backend.backtest.synthetic_data import generate_synthetic_dataset
from backend.backtest.walkforward_engine import run_walk_forward
from backend.backtest.walkforward_models import WalkForwardStatus
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.tests.p8j_fixtures import (
    P8J_NOW,
    STRICT_THRESHOLDS,
    crisis_oos_dataset,
    run_robust,
    walkforward_config,
)


def test_robust_when_thresholds_relaxed():
    evidence = run_robust()
    assert evidence.status is WalkForwardStatus.ROBUST
    assert evidence.valid_split_count == 3
    assert evidence.network_calls == 0
    assert evidence.submitted is False
    assert evidence.order_submission_allowed is False


def test_fragile_when_thresholds_strict():
    evidence = run_walk_forward(
        walkforward_config(thresholds=STRICT_THRESHOLDS), now=P8J_NOW
    )
    assert evidence.status is WalkForwardStatus.FRAGILE
    assert evidence.reason_codes  # at least one fragile reason


def test_crisis_out_of_sample_is_fragile():
    evidence = run_walk_forward(
        walkforward_config(dataset=crisis_oos_dataset(), thresholds=STRICT_THRESHOLDS),
        now=P8J_NOW,
    )
    assert evidence.status is WalkForwardStatus.FRAGILE
    assert evidence.oos_positive_split_ratio < 1


def test_insufficient_splits_fail():
    evidence = run_walk_forward(walkforward_config(min_splits=10), now=P8J_NOW)
    assert evidence.status is WalkForwardStatus.FAIL
    assert "P8J_INSUFFICIENT_SPLITS" in evidence.reason_codes


def test_evidence_is_deterministic():
    assert run_robust().output_fingerprint == run_robust().output_fingerprint


def test_anchored_mode_runs():
    evidence = run_walk_forward(walkforward_config(split_mode="ANCHORED"), now=P8J_NOW)
    assert evidence.split_mode.value == "ANCHORED"
    assert evidence.valid_split_count >= 2


def test_out_of_sample_window_has_no_lookahead():
    config = walkforward_config()
    evidence = run_walk_forward(config, now=P8J_NOW)
    dataset = generate_synthetic_dataset(config.dataset_config)
    by_date: dict = {}
    for bar in dataset.bars:
        by_date.setdefault(bar.date, []).append(bar)
    dates = sorted(by_date)
    split = evidence.splits[0]
    window_dates = [d for d in dates if split.test_start <= d <= split.test_end]
    bars = tuple(
        bar for day in window_dates for bar in sorted(by_date[day], key=lambda b: b.symbol)
    )
    standalone_config = config.base_backtest_config.model_copy(
        update={
            "backtest_id": f"{config.walkforward_id}-s0-test",
            "start_date": window_dates[0],
            "end_date": window_dates[-1],
            "output_fingerprint": None,
        }
    )
    inputs = BacktestInputs(
        bars, paper_fingerprint([bar.model_dump(mode="json") for bar in bars])
    )
    standalone = BacktestEngine().run(standalone_config, inputs)
    # The recorded OOS result depends only on the OOS window, never on train data.
    assert standalone.output_fingerprint == split.test_result_fingerprint
