from decimal import Decimal

from backend.backtest.metrics import (
    calculate_cagr,
    calculate_max_drawdown,
    calculate_sharpe,
    calculate_sortino,
    calculate_total_return,
)
from backend.tests.p8h_fixtures import run


def test_total_return_reference_calculation():
    assert calculate_total_return(Decimal("100"), Decimal("110")) == Decimal("0.10000000")


def test_cagr_reference_calculation():
    assert calculate_cagr(Decimal("100"), Decimal("121"), 730) == Decimal("0.10000000")


def test_max_drawdown_reference_calculation():
    values = [Decimal("100"), Decimal("120"), Decimal("90"), Decimal("110")]
    assert calculate_max_drawdown(values) == Decimal("-0.25000000")


def test_sharpe_reference_calculation_is_deterministic():
    returns = [Decimal("0.01"), Decimal("-0.005"), Decimal("0.02"), Decimal("0")]
    assert calculate_sharpe(returns) == calculate_sharpe(returns)
    assert calculate_sharpe(returns) > 0


def test_sortino_reference_calculation():
    returns = [Decimal("0.01"), Decimal("-0.01"), Decimal("0.02")]
    assert calculate_sortino(returns) > 0


def test_engine_metrics_are_bounded_and_repeatable():
    first, second = run(), run()
    assert first.factor_ic == second.factor_ic
    assert Decimal("-1") <= first.max_drawdown <= 0
    assert first.turnover > 0
