"""Fixture-only deterministic P8H replay engine with an explicit no-submit boundary."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from backend.backtest.metrics import (
    calculate_cagr,
    calculate_factor_ic,
    calculate_max_drawdown,
    calculate_monthly_returns,
    calculate_sharpe,
    calculate_sortino,
    calculate_total_return,
    calculate_turnover,
    calculate_volatility,
    calculate_win_metrics,
    quantize_metric,
)
from backend.backtest.models import (
    BacktestConfig,
    BacktestResult,
    BacktestStatus,
    DailyBar,
    DailyLedgerSnapshot,
    ExecutionPrice,
    HoldingSnapshot,
    RebalanceFrequency,
    TradeReason,
    TradeRecord,
    TradeSide,
    assert_backtest_safe,
    backtest_config_fingerprint,
    backtest_result_fingerprint,
)
from backend.paper_trading.cost_model import PaperCostModel, PaperCostPolicy
from backend.paper_trading.ledger_models import PaperOrderSide, paper_fingerprint


MONEY = Decimal("0.01")


class BacktestInputError(ValueError):
    """Raised for malformed, unsafe, or non-fixture backtest input."""


@dataclass
class _Holding:
    quantity: int
    avg_price: Decimal
    entry_date: date
    entry_score: Decimal
    peak_price: Decimal


@dataclass(frozen=True)
class _TargetAction:
    symbol: str
    target_quantity: int
    reason: TradeReason


@dataclass(frozen=True)
class BacktestInputs:
    bars: tuple[DailyBar, ...]
    data_fingerprint: str


def _money(value: Decimal | int | str) -> Decimal:
    return Decimal(str(value)).quantize(MONEY, rounding=ROUND_HALF_UP)


def load_backtest_inputs(data_dir: str | Path, config: BacktestConfig) -> BacktestInputs:
    root = Path(data_dir)
    if not root.is_dir():
        raise BacktestInputError("backtest data directory does not exist")
    documents = {
        name: _load_json(root / name)
        for name in (
            "prices_3_symbols_60d.json",
            "factors_3_symbols_60d.json",
            "regimes_60d.json",
        )
    }
    scenario = config.fixture_scenario
    prices = _expand_prices(documents["prices_3_symbols_60d.json"], scenario)
    factors = _expand_factors(documents["factors_3_symbols_60d.json"], scenario)
    regimes = _expand_regimes(documents["regimes_60d.json"], scenario)
    bars: list[DailyBar] = []
    for item in prices:
        item_date = date.fromisoformat(str(item["date"]))
        if not config.start_date <= item_date <= config.end_date:
            continue
        symbol = str(item["symbol"])
        payload = dict(item)
        payload["factor_score"] = factors.get((item_date, symbol))
        payload["market_regime"] = regimes.get(item_date)
        bars.append(DailyBar.model_validate(payload))
    if not bars:
        raise BacktestInputError("no price rows in configured date range")
    bars.sort(key=lambda item: (item.date, item.symbol))
    data_payload = [bar.model_dump(mode="json") for bar in bars]
    return BacktestInputs(tuple(bars), paper_fingerprint(data_payload))


def _load_json(path: Path) -> Any:
    if not path.is_file():
        raise BacktestInputError(f"required fixture missing: {path.name}")
    value = json.loads(path.read_text(encoding="utf-8"))
    assert_backtest_safe(value)
    return value


def _fixture_dates(start: str, days: int) -> list[date]:
    current = date.fromisoformat(start)
    values: list[date] = []
    while len(values) < days:
        if current.weekday() < 5:
            values.append(current)
        current += timedelta(days=1)
    return values


def _expand_prices(document: Any, scenario: str = "BASIC") -> list[dict[str, Any]]:
    if isinstance(document, list):
        return [dict(item) for item in document]
    if not isinstance(document, dict) or document.get("schema") != "p8h.fixture.v1":
        raise BacktestInputError("unsupported price fixture schema")
    dates = _fixture_dates(document["start_date"], int(document["days"]))
    missing_values = list(document.get("missing", [])) + list(
        document.get("scenario_missing", {}).get(scenario, [])
    )
    missing = {
        (date.fromisoformat(item["date"]), str(item["symbol"]))
        for item in missing_values
    }
    rows: list[dict[str, Any]] = []
    for spec in document.get("symbols", []):
        symbol = str(spec["symbol"])
        close = Decimal(str(spec["start_price_krw"]))
        raw_pattern = spec.get("scenario_return_patterns", {}).get(
            scenario, spec["daily_return_pattern"]
        )
        pattern = [Decimal(str(item)) for item in raw_pattern]
        if not pattern:
            raise BacktestInputError("daily_return_pattern cannot be empty")
        for index, item_date in enumerate(dates):
            if index:
                close = _money(close * (Decimal("1") + pattern[(index - 1) % len(pattern)]))
            if (item_date, symbol) in missing:
                continue
            open_price = _money(close * (Decimal("1") - pattern[index % len(pattern)] / 3))
            high = max(open_price, close) * Decimal("1.01")
            low = min(open_price, close) * Decimal("0.99")
            rows.append(
                {
                    "date": item_date.isoformat(),
                    "symbol": symbol,
                    "open_krw": _money(open_price),
                    "high_krw": _money(high),
                    "low_krw": _money(low),
                    "close_krw": close,
                    "volume": int(spec.get("volume", 1_000_000)) + index * 1000,
                    "market_cap": _money(close * int(spec.get("shares", 1_000_000))),
                    "sector": spec.get("sector"),
                }
            )
    return rows


def _expand_factors(document: Any, scenario: str = "BASIC") -> dict[tuple[date, str], Decimal]:
    if isinstance(document, list):
        return {
            (date.fromisoformat(str(item["date"])), str(item["symbol"])): Decimal(
                str(item["factor_score"])
            )
            for item in document
        }
    if not isinstance(document, dict) or document.get("schema") != "p8h.fixture.v1":
        raise BacktestInputError("unsupported factor fixture schema")
    dates = _fixture_dates(document["start_date"], int(document["days"]))
    missing_values = list(document.get("missing", [])) + list(
        document.get("scenario_missing", {}).get(scenario, [])
    )
    missing = {
        (date.fromisoformat(item["date"]), str(item["symbol"]))
        for item in missing_values
    }
    output: dict[tuple[date, str], Decimal] = {}
    for symbol, pattern_values in document.get("scores", {}).items():
        pattern = [Decimal(str(item)) for item in pattern_values]
        if not pattern:
            raise BacktestInputError("factor pattern cannot be empty")
        for index, item_date in enumerate(dates):
            if (item_date, str(symbol)) not in missing:
                output[(item_date, str(symbol))] = pattern[index % len(pattern)]
    return output


def _expand_regimes(document: Any, scenario: str = "BASIC") -> dict[date, str]:
    if isinstance(document, list):
        return {date.fromisoformat(str(item["date"])): str(item["market_regime"]) for item in document}
    if not isinstance(document, dict) or document.get("schema") != "p8h.fixture.v1":
        raise BacktestInputError("unsupported regime fixture schema")
    dates = _fixture_dates(document["start_date"], int(document["days"]))
    default = str(document.get("default", "NEUTRAL")).upper()
    raw_overrides = dict(document.get("overrides", {}))
    raw_overrides.update(document.get("scenario_overrides", {}).get(scenario, {}))
    overrides = {date.fromisoformat(key): str(value).upper() for key, value in raw_overrides.items()}
    missing_values = list(document.get("missing_dates", [])) + list(
        document.get("scenario_missing_dates", {}).get(scenario, [])
    )
    missing = {date.fromisoformat(item) for item in missing_values}
    return {item: overrides.get(item, default) for item in dates if item not in missing}


class BacktestEngine:
    """Runs deterministic signal-at-T/execution-at-T+1 analysis only."""

    def run(self, config: BacktestConfig, inputs: BacktestInputs) -> BacktestResult:
        config_fp = backtest_config_fingerprint(config)
        by_date: dict[date, dict[str, DailyBar]] = {}
        for bar in inputs.bars:
            by_date.setdefault(bar.date, {})[bar.symbol] = bar
        dates = sorted(by_date)
        symbols = sorted({bar.symbol for bar in inputs.bars})
        cash = _money(config.initial_cash_krw)
        holdings: dict[str, _Holding] = {}
        last_close: dict[str, Decimal] = {}
        pending: list[_TargetAction] = []
        ledger: list[DailyLedgerSnapshot] = []
        all_trades: list[TradeRecord] = []
        peak_equity = cash
        previous_equity = cash
        factor_observations: dict[date, dict[str, Decimal]] = {}
        close_prices: dict[date, dict[str, Decimal]] = {}
        cost_model = PaperCostModel(
            PaperCostPolicy(
                buy_commission_rate=config.commission_bps / Decimal("10000"),
                sell_commission_rate=config.commission_bps / Decimal("10000"),
                sell_transaction_tax_rate=config.tax_bps / Decimal("10000"),
                slippage_bps=config.slippage_bps,
            )
        )

        for day_index, as_of_date in enumerate(dates):
            day_bars = by_date[as_of_date]
            complete = self._day_complete(day_bars, symbols)
            day_trades: list[TradeRecord] = []
            no_trade_reason: str | None = None
            if complete:
                factor_observations[as_of_date] = {
                    symbol: day_bars[symbol].factor_score  # type: ignore[dict-item]
                    for symbol in symbols
                }
                close_prices[as_of_date] = {
                    symbol: day_bars[symbol].close_krw for symbol in symbols
                }
                for symbol, bar in day_bars.items():
                    last_close[symbol] = bar.close_krw
                    if symbol in holdings:
                        holdings[symbol].peak_price = max(
                            holdings[symbol].peak_price, bar.close_krw
                        )
                if pending:
                    cash, day_trades = self._execute_actions(
                        pending, day_bars, config, cost_model, cash, holdings, as_of_date
                    )
                    all_trades.extend(day_trades)
                pending = self._build_next_actions(
                    config,
                    as_of_date,
                    day_index,
                    dates[day_index - 1] if day_index else None,
                    day_bars,
                    cash,
                    holdings,
                )
                if not day_trades and not pending:
                    no_trade_reason = "NO_REBALANCE_OR_EXIT_SIGNAL"
            else:
                pending = []
                no_trade_reason = "MISSING_REQUIRED_DATA"

            position_value = _money(
                sum(
                    (holding.quantity * last_close.get(symbol, holding.avg_price))
                    for symbol, holding in holdings.items()
                )
            )
            equity = _money(cash + position_value)
            peak_equity = max(peak_equity, equity)
            daily_return = (
                quantize_metric((equity / previous_equity) - Decimal("1"))
                if previous_equity > 0
                else Decimal("0")
            )
            drawdown = (
                quantize_metric((equity / peak_equity) - Decimal("1"))
                if peak_equity > 0
                else Decimal("0")
            )
            holding_snapshots = [
                HoldingSnapshot(
                    symbol=symbol,
                    quantity=holding.quantity,
                    avg_price_krw=holding.avg_price,
                    close_price_krw=last_close.get(symbol, holding.avg_price),
                    market_value_krw=_money(
                        holding.quantity * last_close.get(symbol, holding.avg_price)
                    ),
                    peak_price_krw=holding.peak_price,
                    entry_date=holding.entry_date,
                    entry_factor_score=holding.entry_score,
                )
                for symbol, holding in sorted(holdings.items())
            ]
            ledger.append(
                DailyLedgerSnapshot(
                    date=as_of_date,
                    cash_krw=cash,
                    position_value_krw=position_value,
                    total_equity_krw=equity,
                    daily_return=daily_return,
                    drawdown=drawdown,
                    holdings=holding_snapshots,
                    trades=day_trades,
                    no_trade_reason=no_trade_reason,
                )
            )
            previous_equity = equity

        return self._result(config, config_fp, inputs.data_fingerprint, ledger, all_trades, factor_observations, close_prices)

    @staticmethod
    def _day_complete(day_bars: dict[str, DailyBar], symbols: list[str]) -> bool:
        return all(
            symbol in day_bars
            and day_bars[symbol].factor_score is not None
            and day_bars[symbol].market_regime is not None
            for symbol in symbols
        )

    def _build_next_actions(
        self,
        config: BacktestConfig,
        as_of_date: date,
        day_index: int,
        previous_date: date | None,
        bars: dict[str, DailyBar],
        cash: Decimal,
        holdings: dict[str, _Holding],
    ) -> list[_TargetAction]:
        actions: dict[str, _TargetAction] = {}
        exited: set[str] = set()
        for symbol, holding in sorted(holdings.items()):
            reason = self._exit_reason(config, as_of_date, bars[symbol], holding)
            if reason is not None:
                actions[symbol] = _TargetAction(symbol, 0, reason)
                exited.add(symbol)
        if not self._is_rebalance_day(
            config.rebalance_frequency, as_of_date, day_index, previous_date
        ):
            return list(actions.values())
        ranked = sorted(
            (bar for bar in bars.values() if bar.symbol not in exited),
            key=lambda item: (item.factor_score or Decimal("-999"), item.symbol),
            reverse=True,
        )[: config.max_position_count]
        equity = cash + sum(
            holding.quantity * bars[symbol].close_krw
            for symbol, holding in holdings.items()
            if symbol in bars
        )
        weight = min(
            config.target_weight_cap,
            Decimal("1") / Decimal(max(1, len(ranked))),
        )
        targets = {
            bar.symbol: int((equity * weight) / bar.close_krw) for bar in ranked
        }
        for symbol in set(holdings) | set(targets):
            if symbol in exited:
                continue
            target = targets.get(symbol, 0)
            current = holdings[symbol].quantity if symbol in holdings else 0
            if target != current:
                actions[symbol] = _TargetAction(symbol, target, TradeReason.REBALANCE)
        return [actions[key] for key in sorted(actions)]

    @staticmethod
    def _is_rebalance_day(
        frequency: RebalanceFrequency,
        current: date,
        index: int,
        previous: date | None,
    ) -> bool:
        if frequency is RebalanceFrequency.DAILY:
            return True
        if frequency is RebalanceFrequency.WEEKLY:
            return index % 5 == 0
        return previous is None or (current.year, current.month) != (
            previous.year,
            previous.month,
        )

    @staticmethod
    def _exit_reason(
        config: BacktestConfig,
        as_of_date: date,
        bar: DailyBar,
        holding: _Holding,
    ) -> TradeReason | None:
        regime = bar.market_regime or ""
        score = bar.factor_score if bar.factor_score is not None else Decimal("0")
        loss_return = (bar.close_krw / holding.avg_price) - Decimal("1")
        trailing = (bar.close_krw / holding.peak_price) - Decimal("1")
        holding_days = (as_of_date - holding.entry_date).days
        if regime == "KILL_SWITCH":
            return TradeReason.EXIT_KILL_SWITCH
        if regime == "CRISIS":
            return TradeReason.EXIT_REGIME_CRISIS
        if loss_return <= config.stop_loss_pct:
            return TradeReason.EXIT_STOP_LOSS
        if trailing <= config.trailing_stop_pct:
            return TradeReason.EXIT_TRAILING_STOP
        if loss_return >= config.take_profit_pct:
            return TradeReason.EXIT_TAKE_PROFIT
        if holding_days >= config.max_holding_days:
            return TradeReason.EXIT_MAX_HOLDING
        if score <= config.score_decay_exit_threshold:
            return TradeReason.EXIT_SCORE_DECAY
        return None

    def _execute_actions(
        self,
        actions: list[_TargetAction],
        bars: dict[str, DailyBar],
        config: BacktestConfig,
        cost_model: PaperCostModel,
        cash: Decimal,
        holdings: dict[str, _Holding],
        trade_date: date,
    ) -> tuple[Decimal, list[TradeRecord]]:
        output: list[TradeRecord] = []
        ordered = sorted(
            actions,
            key=lambda item: (0 if item.target_quantity < holdings.get(item.symbol, _Holding(0, Decimal("1"), trade_date, Decimal("0"), Decimal("1"))).quantity else 1, item.symbol),
        )
        for action in ordered:
            if action.symbol not in bars:
                continue
            current = holdings[action.symbol].quantity if action.symbol in holdings else 0
            delta = action.target_quantity - current
            if delta == 0:
                continue
            side = TradeSide.BUY if delta > 0 else TradeSide.SELL
            quantity = abs(delta)
            reference = (
                bars[action.symbol].open_krw
                if config.execution_price is ExecutionPrice.OPEN_NEXT
                else bars[action.symbol].close_krw
            )
            if side is TradeSide.BUY:
                quantity = self._affordable_quantity(cost_model, cash, quantity, reference)
                if quantity <= 0:
                    continue
            cost = cost_model.calculate(
                side=PaperOrderSide(side.value), quantity=quantity, reference_price_krw=reference
            )
            realized: Decimal | None = None
            if side is TradeSide.BUY:
                old = holdings.get(action.symbol)
                cash = _money(cash + cost.net_cash_impact_krw)
                if old:
                    new_quantity = old.quantity + quantity
                    avg = _money(
                        (old.avg_price * old.quantity + cost.execution_price_krw * quantity)
                        / new_quantity
                    )
                    holdings[action.symbol] = _Holding(
                        new_quantity, avg, old.entry_date, old.entry_score, max(old.peak_price, cost.execution_price_krw)
                    )
                else:
                    holdings[action.symbol] = _Holding(
                        quantity,
                        cost.execution_price_krw,
                        trade_date,
                        bars[action.symbol].factor_score or Decimal("0"),
                        cost.execution_price_krw,
                    )
            else:
                old = holdings[action.symbol]
                quantity = min(quantity, old.quantity)
                if quantity != cost.quantity:
                    cost = cost_model.calculate(
                        side=PaperOrderSide.SELL,
                        quantity=quantity,
                        reference_price_krw=reference,
                    )
                cash = _money(cash + cost.net_cash_impact_krw)
                realized = _money(
                    cost.net_cash_impact_krw - old.avg_price * quantity
                )
                if quantity == old.quantity:
                    del holdings[action.symbol]
                else:
                    old.quantity -= quantity
            payload = {
                "date": trade_date.isoformat(),
                "symbol": action.symbol,
                "side": side.value,
                "quantity": quantity,
                "execution_price_krw": str(cost.execution_price_krw),
                "reason": action.reason.value,
                "sequence": len(output),
            }
            output.append(
                TradeRecord(
                    trade_id="BT-" + paper_fingerprint(payload)[:24],
                    date=trade_date,
                    symbol=action.symbol,
                    side=side,
                    quantity=quantity,
                    execution_price_krw=cost.execution_price_krw,
                    gross_notional_krw=cost.gross_notional_krw,
                    commission_krw=cost.commission_krw,
                    tax_krw=cost.transaction_tax_krw,
                    slippage_krw=cost.slippage_cost_krw,
                    net_cash_delta_krw=cost.net_cash_impact_krw,
                    reason=action.reason,
                    realized_pnl_krw=realized,
                )
            )
        return cash, output

    @staticmethod
    def _affordable_quantity(
        cost_model: PaperCostModel,
        cash: Decimal,
        desired: int,
        reference: Decimal,
    ) -> int:
        low, high = 0, desired
        while low < high:
            middle = (low + high + 1) // 2
            cost = cost_model.calculate(side=PaperOrderSide.BUY, quantity=middle, reference_price_krw=reference)
            if -cost.net_cash_impact_krw <= cash:
                low = middle
            else:
                high = middle - 1
        return low

    @staticmethod
    def _result(
        config: BacktestConfig,
        config_fp: str,
        data_fp: str,
        ledger: list[DailyLedgerSnapshot],
        trades: list[TradeRecord],
        factors: dict[date, dict[str, Decimal]],
        closes: dict[date, dict[str, Decimal]],
    ) -> BacktestResult:
        start = config.initial_cash_krw
        end = ledger[-1].total_equity_krw
        returns = [item.daily_return for item in ledger[1:]]
        win_rate, ratio = calculate_win_metrics(trades)
        average_equity = sum((item.total_equity_krw for item in ledger), Decimal("0")) / len(ledger)
        exit_distribution: dict[str, int] = {}
        for trade in trades:
            if trade.reason is not TradeReason.REBALANCE:
                exit_distribution[trade.reason.value] = exit_distribution.get(trade.reason.value, 0) + 1
        top = sorted(
            trades,
            key=lambda item: (abs(item.realized_pnl_krw or Decimal("0")), item.gross_notional_krw, item.trade_id),
            reverse=True,
        )[:10]
        payload: dict[str, Any] = {
            "backtest_id": config.backtest_id,
            "schema_version": "p8h.v1",
            "status": BacktestStatus.COMPLETED,
            "config_fingerprint": config_fp,
            "data_fingerprint": data_fp,
            "trade_count": len(trades),
            "start_equity_krw": _money(start),
            "end_equity_krw": end,
            "total_return_pct": calculate_total_return(start, end),
            "cagr": calculate_cagr(start, end, max(1, (ledger[-1].date - ledger[0].date).days)),
            "volatility": calculate_volatility(returns),
            "sharpe": calculate_sharpe(returns),
            "sortino": calculate_sortino(returns),
            "max_drawdown": calculate_max_drawdown(item.total_equity_krw for item in ledger),
            "win_rate": win_rate,
            "avg_profit_loss_ratio": ratio,
            "turnover": calculate_turnover(trades, average_equity),
            "factor_ic": calculate_factor_ic(factors, closes),
            "monthly_returns": calculate_monthly_returns(ledger),
            "top_trades": top,
            "exit_reason_distribution": dict(sorted(exit_distribution.items())),
            "daily_ledger": ledger,
            "reason_codes": ["BACKTEST_COMPLETED", "FIXTURE_ONLY", "NO_SUBMIT", "LOOK_AHEAD_GUARDED"],
            "network_calls": 0,
            "virtual_execution_allowed": False,
            "order_submission_allowed": False,
            "hashkey_allowed": False,
            "signing_allowed": False,
            "cash_order_allowed": False,
            "oms_submit_allowed": False,
            "submitted": False,
            "order_endpoint_called": False,
            "signing_endpoint_called": False,
            "cash_order_endpoint_called": False,
            "oms_submit_attempted": False,
            "live_auto_enabled": False,
            "kis_real_order_enabled": False,
        }
        payload["output_fingerprint"] = backtest_result_fingerprint(payload)
        result = BacktestResult.model_validate(payload)
        assert_backtest_safe(result)
        return result
