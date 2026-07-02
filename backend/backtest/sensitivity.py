"""Parameter sensitivity sweeps over a fixed dataset for P8J."""

from __future__ import annotations

from decimal import Decimal

from backend.backtest.engine import BacktestEngine, BacktestInputs
from backend.backtest.models import BacktestConfig
from backend.backtest.synthetic_data import SyntheticDataset
from backend.backtest.walkforward_models import (
    SensitivityAxis,
    SensitivityPoint,
)


_INT_PARAMETERS = {"max_holding_days", "max_position_count"}


def _canonical(name: str, value: Decimal | int) -> str:
    if name in _INT_PARAMETERS:
        return str(int(value))
    return format(Decimal(value).normalize(), "f")


def grid_values(base_config: BacktestConfig, name: str, points: int) -> list[Decimal | int]:
    base = getattr(base_config, name)
    if name in _INT_PARAMETERS:
        base_int = int(base)
        step = max(1, round(base_int * 0.25))
        center = points // 2
        raw = [base_int + (index - center) * step for index in range(points)]
        values = [value for value in raw if value >= 1]
        deduped = list(dict.fromkeys(values))
        if len(deduped) < 2:
            deduped = [max(1, base_int), max(1, base_int) + 1]
        return deduped
    base_decimal = Decimal(base)
    factors = [
        Decimal("0.5") + Decimal(index) * (Decimal("1.0") / Decimal(points - 1))
        for index in range(points)
    ]
    values = []
    for factor in factors:
        candidate = (base_decimal * factor).quantize(Decimal("0.00000001"))
        values.append(candidate)
    return list(dict.fromkeys(values))


def apply_parameter(
    base_config: BacktestConfig, name: str, value: Decimal | int, *, backtest_id: str
) -> BacktestConfig:
    update = {name: value, "backtest_id": backtest_id, "output_fingerprint": None}
    return base_config.model_copy(update=update)


def run_sensitivity_axis(
    base_config: BacktestConfig,
    dataset: SyntheticDataset,
    name: str,
    *,
    grid_points: int,
    fragile_return_threshold: Decimal,
) -> SensitivityAxis:
    engine = BacktestEngine()
    inputs = BacktestInputs(dataset.bars, dataset.dataset_fingerprint)
    points: list[SensitivityPoint] = []
    for index, value in enumerate(grid_values(base_config, name, grid_points)):
        config = apply_parameter(
            base_config, name, value, backtest_id=f"{base_config.backtest_id}-{name}-{index}"
        )
        result = engine.run(config, inputs)
        points.append(
            SensitivityPoint(
                parameter_value=_canonical(name, value),
                result_fingerprint=result.output_fingerprint,
                sharpe=result.sharpe,
                total_return_pct=result.total_return_pct,
                max_drawdown=result.max_drawdown,
            )
        )
    fragile, reason = judge_axis_fragile(points, fragile_return_threshold)
    sharpes = [point.sharpe for point in points]
    returns = [point.total_return_pct for point in points]
    return SensitivityAxis(
        parameter_name=name,
        points=points,
        sharpe_range=max(sharpes) - min(sharpes),
        sharpe_std=_std(sharpes),
        total_return_range=max(returns) - min(returns),
        monotonic_sharpe=_is_monotonic(sharpes),
        fragile=fragile,
        fragile_reason=reason,
    )


def judge_axis_fragile(
    points: list[SensitivityPoint], fragile_return_threshold: Decimal
) -> tuple[bool, str]:
    sharpes = [point.sharpe for point in points]
    for left, right in zip(sharpes, sharpes[1:], strict=False):
        if left != 0 and right != 0 and (left > 0) != (right > 0):
            return True, "SHARPE_SIGN_FLIP"
    returns = [point.total_return_pct for point in points]
    if max(returns) - min(returns) > fragile_return_threshold:
        return True, "RETURN_RANGE_EXCEEDED"
    return False, ""


def _is_monotonic(values: list[Decimal]) -> bool:
    non_decreasing = all(a <= b for a, b in zip(values, values[1:], strict=False))
    non_increasing = all(a >= b for a, b in zip(values, values[1:], strict=False))
    return non_decreasing or non_increasing


def _std(values: list[Decimal]) -> Decimal:
    if len(values) < 2:
        return Decimal("0")
    mean = sum(values, Decimal("0")) / Decimal(len(values))
    variance = sum(((value - mean) ** 2 for value in values), Decimal("0")) / Decimal(
        len(values)
    )
    return Decimal(str(variance.sqrt())).quantize(Decimal("0.00000001"))
