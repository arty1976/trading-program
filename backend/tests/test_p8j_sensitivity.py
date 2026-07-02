from __future__ import annotations

from decimal import Decimal

from backend.backtest.sensitivity import (
    grid_values,
    judge_axis_fragile,
    run_sensitivity_axis,
)
from backend.backtest.synthetic_data import generate_synthetic_dataset
from backend.backtest.walkforward_models import SensitivityPoint
from backend.tests.p8j_fixtures import base_backtest_config, dataset_config


def _point(value: str, sharpe: str, ret: str) -> SensitivityPoint:
    return SensitivityPoint(
        parameter_value=value,
        result_fingerprint="a" * 64,
        sharpe=Decimal(sharpe),
        total_return_pct=Decimal(ret),
        max_drawdown=Decimal("-0.1"),
    )


def test_grid_values_decimal_centered_on_base():
    config = base_backtest_config(stop_loss_pct="-0.08")
    values = grid_values(config, "stop_loss_pct", 5)
    assert len(values) == 5
    assert min(values) < Decimal("-0.08") < max(values)
    assert all(v < 0 for v in values)


def test_grid_values_integer_parameter():
    config = base_backtest_config(max_position_count=5)
    values = grid_values(config, "max_position_count", 5)
    assert all(isinstance(v, int) and v >= 1 for v in values)
    assert 5 in values


def test_judge_axis_fragile_sign_flip():
    points = [_point("1", "0.5", "0.1"), _point("2", "-0.4", "0.1")]
    fragile, reason = judge_axis_fragile(points, Decimal("100"))
    assert fragile and reason == "SHARPE_SIGN_FLIP"


def test_judge_axis_fragile_return_range():
    points = [_point("1", "0.5", "0.05"), _point("2", "0.6", "0.90")]
    fragile, reason = judge_axis_fragile(points, Decimal("0.5"))
    assert fragile and reason == "RETURN_RANGE_EXCEEDED"


def test_judge_axis_stable():
    points = [_point("1", "0.5", "0.10"), _point("2", "0.55", "0.12")]
    fragile, reason = judge_axis_fragile(points, Decimal("0.5"))
    assert not fragile and reason == ""


def test_run_sensitivity_axis_produces_grid_points():
    dataset = generate_synthetic_dataset(dataset_config(seed=6, symbol_count=6, trading_days=120))
    config = base_backtest_config(
        start_date=dataset.bars[0].date, end_date=dataset.bars[-1].date
    )
    axis = run_sensitivity_axis(
        config, dataset, "slippage_bps", grid_points=3, fragile_return_threshold=Decimal("100")
    )
    assert axis.parameter_name == "slippage_bps"
    assert len(axis.points) == 3
    assert isinstance(axis.monotonic_sharpe, bool)
