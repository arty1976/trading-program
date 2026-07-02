from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from zoneinfo import ZoneInfo

from backend.backtest.models import BacktestConfig
from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    Normalization,
    baseline_factor_scoring_policy,
)
from backend.backtest.synthetic_data import MultiFactorDataConfig
from backend.backtest.factor_comparison_engine import run_factor_comparison
from backend.backtest.factor_comparison_models import (
    ComparisonThresholds,
    FactorComparisonConfig,
    WalkForwardTemplate,
)


P8K_NOW = datetime(2026, 7, 3, 12, 0, tzinfo=ZoneInfo("Asia/Seoul"))
P8K_START = date(2024, 1, 1)
IMPROVED_SEEDS = [7, 11, 23, 31]


def multifactor_config(seed: int = 7, **updates) -> MultiFactorDataConfig:
    payload = {
        "seed": seed,
        "symbol_count": 16,
        "trading_days": 240,
        "start_date": P8K_START,
    }
    payload.update(updates)
    return MultiFactorDataConfig.model_validate(payload)


def baseline_policy() -> FactorScoringPolicy:
    return baseline_factor_scoring_policy(tuple(multifactor_config().factor_specs))


def improved_policy() -> FactorScoringPolicy:
    weights = {name: Decimal("0") for name in multifactor_config().factor_specs}
    weights.update(
        {"value": Decimal("0.5"), "quality": Decimal("0.35"), "flow": Decimal("0.15")}
    )
    return FactorScoringPolicy(
        policy_version="improved.v1",
        normalization=Normalization.RANK,
        winsorize_enabled=True,
        sector_neutralize=False,
        factor_weights=weights,
    )


def base_backtest_config(**updates) -> BacktestConfig:
    payload = {
        "backtest_id": "p8k-base",
        "start_date": P8K_START,
        "end_date": date(2024, 1, 2),
        "initial_cash_krw": "100000000",
        "rebalance_frequency": "WEEKLY",
        "execution_price": "OPEN_NEXT",
        "commission_bps": "15",
        "tax_bps": "23",
        "slippage_bps": "5",
        "max_position_count": 5,
        "target_weight_cap": "0.25",
        "factor_policy_version": "factor.v1",
        "exit_policy_version": "exit.v1",
    }
    payload.update(updates)
    return BacktestConfig.model_validate(payload)


def comparison_config(
    *,
    seeds: list[int] | None = None,
    improved: FactorScoringPolicy | None = None,
    **updates,
) -> FactorComparisonConfig:
    payload = {
        "comparison_id": "p8k-cmp",
        "seeds": seeds if seeds is not None else IMPROVED_SEEDS,
        "multifactor_config": multifactor_config(),
        "baseline_policy": baseline_policy(),
        "improved_policy": improved if improved is not None else improved_policy(),
        "base_backtest_config": base_backtest_config(),
        "walkforward_template": WalkForwardTemplate(
            train_days=120,
            test_days=60,
            step_days=60,
            min_splits=2,
            sensitivity_parameters=["slippage_bps"],
            sensitivity_grid_points=2,
        ),
        "judgment": ComparisonThresholds(),
    }
    payload.update(updates)
    return FactorComparisonConfig.model_validate(payload)


@lru_cache(maxsize=1)
def improved_evidence():
    return run_factor_comparison(comparison_config(), now=P8K_NOW)


@lru_cache(maxsize=1)
def not_improved_evidence():
    return run_factor_comparison(
        comparison_config(improved=baseline_policy()), now=P8K_NOW
    )


def improved_evidence_document():
    return {
        "schema_version": "p8k.v1",
        "factor_comparison_evidence": improved_evidence().model_dump(mode="json"),
    }
