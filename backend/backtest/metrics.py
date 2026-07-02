"""Deterministic performance metrics for P8H/P8J.

Annualization conventions (documented for cross-window comparison in P8J):

- Volatility, Sharpe, and Sortino annualize daily returns with ``sqrt(252)``
  (trading-day basis) and assume a risk-free rate of 0.
- CAGR uses a calendar-day basis (``365`` days per year).
- ``calculate_factor_ic`` is a Pearson information coefficient on raw factor
  scores; ``calculate_rank_ic`` is the rank (Spearman) information coefficient
  used by P8J walk-forward evidence.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import sqrt
from statistics import fmean, pstdev
from typing import Iterable

from backend.backtest.models import DailyLedgerSnapshot, MonthlyReturn, TradeRecord


MIN_IC_PAIRS = 5


METRIC_QUANTUM = Decimal("0.00000001")


def quantize_metric(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(METRIC_QUANTUM, rounding=ROUND_HALF_UP)


def calculate_total_return(start: Decimal, end: Decimal) -> Decimal:
    return quantize_metric((end / start) - Decimal("1")) if start > 0 else Decimal("0")


def calculate_cagr(start: Decimal, end: Decimal, days: int) -> Decimal:
    if start <= 0 or end <= 0 or days <= 0:
        return Decimal("0")
    return quantize_metric((float(end / start) ** (365.0 / days)) - 1.0)


def calculate_volatility(returns: Iterable[Decimal]) -> Decimal:
    values = [float(item) for item in returns]
    if len(values) < 2:
        return Decimal("0")
    return quantize_metric(pstdev(values) * sqrt(252.0))


def calculate_sharpe(returns: Iterable[Decimal]) -> Decimal:
    values = [float(item) for item in returns]
    if len(values) < 2 or pstdev(values) == 0:
        return Decimal("0")
    return quantize_metric(fmean(values) / pstdev(values) * sqrt(252.0))


def calculate_sortino(returns: Iterable[Decimal]) -> Decimal:
    values = [float(item) for item in returns]
    downside = [min(item, 0.0) for item in values]
    if len(values) < 2:
        return Decimal("0")
    downside_deviation = sqrt(fmean(item * item for item in downside))
    if downside_deviation == 0:
        return Decimal("0")
    return quantize_metric(fmean(values) / downside_deviation * sqrt(252.0))


def calculate_max_drawdown(equities: Iterable[Decimal]) -> Decimal:
    peak = Decimal("0")
    worst = Decimal("0")
    for equity in equities:
        peak = max(peak, equity)
        if peak > 0:
            worst = min(worst, (equity / peak) - Decimal("1"))
    return quantize_metric(worst)


def calculate_turnover(trades: Iterable[TradeRecord], average_equity: Decimal) -> Decimal:
    if average_equity <= 0:
        return Decimal("0")
    gross = sum((trade.gross_notional_krw for trade in trades), Decimal("0"))
    return quantize_metric(gross / average_equity)


def calculate_win_metrics(trades: Iterable[TradeRecord]) -> tuple[Decimal, Decimal]:
    pnls = [trade.realized_pnl_krw for trade in trades if trade.realized_pnl_krw is not None]
    if not pnls:
        return Decimal("0"), Decimal("0")
    wins = [item for item in pnls if item > 0]
    losses = [abs(item) for item in pnls if item < 0]
    win_rate = quantize_metric(Decimal(len(wins)) / Decimal(len(pnls)))
    if not wins or not losses:
        ratio = Decimal("0")
    else:
        ratio = quantize_metric((sum(wins) / len(wins)) / (sum(losses) / len(losses)))
    return win_rate, ratio


def calculate_monthly_returns(ledger: list[DailyLedgerSnapshot]) -> list[MonthlyReturn]:
    grouped: dict[str, list[DailyLedgerSnapshot]] = defaultdict(list)
    for snapshot in ledger:
        grouped[snapshot.date.strftime("%Y-%m")].append(snapshot)
    output: list[MonthlyReturn] = []
    previous_equity = ledger[0].total_equity_krw if ledger else Decimal("0")
    for month in sorted(grouped):
        end_equity = grouped[month][-1].total_equity_krw
        value = (
            quantize_metric((end_equity / previous_equity) - Decimal("1"))
            if previous_equity > 0
            else Decimal("0")
        )
        output.append(MonthlyReturn(month=month, return_pct=value))
        previous_equity = end_equity
    return output


def pearson(values: list[tuple[Decimal, Decimal]]) -> Decimal:
    if len(values) < 2:
        return Decimal("0")
    xs = [float(left) for left, _ in values]
    ys = [float(right) for _, right in values]
    x_mean, y_mean = fmean(xs), fmean(ys)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True))
    denominator = sqrt(
        sum((x - x_mean) ** 2 for x in xs)
        * sum((y - y_mean) ** 2 for y in ys)
    )
    return quantize_metric(numerator / denominator) if denominator else Decimal("0")


def calculate_factor_ic(
    factor_observations: dict[date, dict[str, Decimal]],
    close_prices: dict[date, dict[str, Decimal]],
) -> Decimal:
    dates = sorted(set(factor_observations) & set(close_prices))
    daily: list[Decimal] = []
    for index, signal_date in enumerate(dates[:-1]):
        next_date = dates[index + 1]
        pairs: list[tuple[Decimal, Decimal]] = []
        for symbol, score in factor_observations[signal_date].items():
            current = close_prices[signal_date].get(symbol)
            future = close_prices[next_date].get(symbol)
            if current and future:
                pairs.append((score, (future / current) - Decimal("1")))
        if len(pairs) >= 2:
            daily.append(pearson(pairs))
    return quantize_metric(sum(daily) / len(daily)) if daily else Decimal("0")


def _rank(values: list[Decimal]) -> list[Decimal]:
    """Return average (fractional) ranks so ties share the mean rank."""
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [Decimal("0")] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        shared = Decimal(sum(range(position, end + 1))) / Decimal(end - position + 1)
        for index in range(position, end + 1):
            ranks[order[index]] = shared
        position = end + 1
    return ranks


def calculate_rank_ic(
    factor_observations: dict[date, dict[str, Decimal]],
    close_prices: dict[date, dict[str, Decimal]],
    *,
    min_pairs: int = MIN_IC_PAIRS,
) -> tuple[Decimal, int]:
    """Rank (Spearman) IC of factor score vs next-day return.

    Returns the mean daily rank IC and the number of days with enough pairs.
    Days with fewer than ``min_pairs`` symbol pairs are skipped.
    """
    dates = sorted(set(factor_observations) & set(close_prices))
    daily: list[Decimal] = []
    for index, signal_date in enumerate(dates[:-1]):
        next_date = dates[index + 1]
        symbols: list[str] = []
        scores: list[Decimal] = []
        forwards: list[Decimal] = []
        for symbol, score in factor_observations[signal_date].items():
            current = close_prices[signal_date].get(symbol)
            future = close_prices[next_date].get(symbol)
            if current and future:
                symbols.append(symbol)
                scores.append(score)
                forwards.append((future / current) - Decimal("1"))
        if len(symbols) < min_pairs:
            continue
        pairs = list(zip(_rank(scores), _rank(forwards), strict=True))
        daily.append(pearson(pairs))
    if not daily:
        return Decimal("0"), 0
    return quantize_metric(sum(daily) / len(daily)), len(daily)
