from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.backtest.models import BacktestConfig
from backend.backtest.synthetic_data import (
    RegimeSegment,
    SyntheticDataConfig,
    SyntheticRegime,
)
from backend.backtest.walkforward_engine import run_walk_forward
from backend.backtest.walkforward_models import RobustnessThresholds, WalkForwardConfig


P8J_NOW = datetime(2026, 7, 2, 12, 0, tzinfo=ZoneInfo("Asia/Seoul"))
P8J_START = date(2024, 1, 1)

# Relaxed thresholds accept realistic OOS decay -> exercises the ROBUST verdict.
ROBUST_THRESHOLDS = RobustnessThresholds(
    min_oos_sharpe=Decimal("-100"),
    max_sharpe_degradation_pct=Decimal("10"),
    min_oos_positive_split_ratio=Decimal("0"),
    fragile_return_threshold=Decimal("100"),
)
# Strict thresholds so ordinary OOS Sharpe decay is judged FRAGILE.
STRICT_THRESHOLDS = RobustnessThresholds(
    min_oos_sharpe=Decimal("0"),
    max_sharpe_degradation_pct=Decimal("0.10"),
    min_oos_positive_split_ratio=Decimal("0.9"),
    fragile_return_threshold=Decimal("0.5"),
)


def dataset_config(**updates) -> SyntheticDataConfig:
    payload = {
        "seed": 11,
        "symbol_count": 8,
        "trading_days": 300,
        "start_date": P8J_START,
    }
    payload.update(updates)
    return SyntheticDataConfig.model_validate(payload)


def base_backtest_config(**updates) -> BacktestConfig:
    payload = {
        "backtest_id": "wf-base",
        "start_date": P8J_START,
        "end_date": date(2024, 1, 2),
        "initial_cash_krw": "100000000",
        "rebalance_frequency": "WEEKLY",
        "execution_price": "OPEN_NEXT",
        "commission_bps": "15",
        "tax_bps": "23",
        "slippage_bps": "5",
        "max_position_count": 4,
        "target_weight_cap": "0.25",
        "factor_policy_version": "factor.v1",
        "exit_policy_version": "exit.v1",
    }
    payload.update(updates)
    return BacktestConfig.model_validate(payload)


def walkforward_config(
    *,
    thresholds: RobustnessThresholds = ROBUST_THRESHOLDS,
    dataset: SyntheticDataConfig | None = None,
    **updates,
) -> WalkForwardConfig:
    dataset = dataset or dataset_config()
    payload = {
        "walkforward_id": "wf-test",
        "seed": dataset.seed,
        "dataset_config": dataset,
        "base_backtest_config": base_backtest_config(),
        "split_mode": "ROLLING",
        "train_days": 120,
        "test_days": 60,
        "step_days": 60,
        "min_splits": 2,
        "thresholds": thresholds,
        "sensitivity_grid_points": 3,
    }
    payload.update(updates)
    return WalkForwardConfig.model_validate(payload)


def run_robust(**updates):
    return run_walk_forward(walkforward_config(**updates), now=P8J_NOW)


def crisis_oos_dataset() -> SyntheticDataConfig:
    """Train regions trade well, but the last window is CRISIS -> fragile OOS."""
    return dataset_config(
        regime_schedule=[
            RegimeSegment(regime=SyntheticRegime.RISK_ON, days=180),
            RegimeSegment(regime=SyntheticRegime.CRISIS, days=120),
        ]
    )
