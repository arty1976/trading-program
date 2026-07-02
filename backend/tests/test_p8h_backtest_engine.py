from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from backend.backtest.engine import BacktestEngine, BacktestInputs, load_backtest_inputs
from backend.backtest.models import DailyBar, TradeReason
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.tests.p8h_fixtures import P8H_FIXTURES, config, run


def test_three_symbol_sixty_day_fixture_replays_to_completion():
    result = run()
    assert len(result.daily_ledger) == 60
    assert result.trade_count > 0
    assert result.end_equity_krw > 0


def test_same_config_and_data_have_identical_fingerprint():
    assert run().output_fingerprint == run().output_fingerprint


def test_crash_scenario_generates_stop_loss_exit_records():
    result = run("config_crash.json")
    exits = [
        trade
        for day in result.daily_ledger
        for trade in day.trades
        if trade.reason is TradeReason.EXIT_STOP_LOSS
    ]
    assert exits
    assert result.max_drawdown < Decimal("-0.10")


def test_missing_day_is_no_trade_and_holdings_are_preserved():
    result = run(fixture_scenario="MISSING", backtest_id="p8h-missing-day")
    missing_index = next(
        index
        for index, day in enumerate(result.daily_ledger)
        if day.no_trade_reason == "MISSING_REQUIRED_DATA"
    )
    day = result.daily_ledger[missing_index]
    previous = result.daily_ledger[missing_index - 1]
    assert day.trades == []
    assert [(item.symbol, item.quantity) for item in day.holdings] == [
        (item.symbol, item.quantity) for item in previous.holdings
    ]


def test_cost_tax_and_slippage_are_included():
    result = run("config_sideways.json")
    assert sum(trade.commission_krw for day in result.daily_ledger for trade in day.trades) > 0
    assert sum(trade.slippage_krw for day in result.daily_ledger for trade in day.trades) > 0
    assert any(
        trade.tax_krw > 0
        for day in result.daily_ledger
        for trade in day.trades
        if trade.side.value == "SELL"
    )


def test_future_bar_change_cannot_change_prior_daily_evidence():
    value = config()
    inputs = load_backtest_inputs(P8H_FIXTURES, value)
    bars = list(inputs.bars)
    last = bars[-1]
    bars[-1] = DailyBar.model_validate(
        {**last.model_dump(mode="python"), "factor_score": Decimal("-99")}
    )
    changed = BacktestInputs(tuple(bars), paper_fingerprint([bar.model_dump(mode="json") for bar in bars]))
    original_result = BacktestEngine().run(value, inputs)
    changed_result = BacktestEngine().run(value, changed)
    assert original_result.daily_ledger[:-1] == changed_result.daily_ledger[:-1]


def test_signal_is_not_executed_on_same_day():
    result = run()
    assert result.daily_ledger[0].trades == []
    assert result.daily_ledger[1].trades


def test_basic_replay_uses_only_fixture_data():
    result = run()
    assert result.network_calls == 0
    assert "FIXTURE_ONLY" in result.reason_codes
