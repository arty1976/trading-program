"""Secret-safe JSON and Markdown reporting for P8H."""

from __future__ import annotations

from typing import Any

from backend.backtest.models import BacktestResult, assert_backtest_safe


def export_backtest_json(result: BacktestResult) -> dict[str, Any]:
    assert_backtest_safe(result)
    return {"backtest_result": result.model_dump(mode="json")}


def render_backtest_markdown(result: BacktestResult) -> str:
    assert_backtest_safe(result)
    metrics = [
        ("Total return", result.total_return_pct),
        ("CAGR", result.cagr),
        ("Annualized volatility", result.volatility),
        ("Sharpe", result.sharpe),
        ("Sortino", result.sortino),
        ("Maximum drawdown", result.max_drawdown),
        ("Win rate", result.win_rate),
        ("Average profit/loss ratio", result.avg_profit_loss_ratio),
        ("Turnover", result.turnover),
        ("Factor IC", result.factor_ic),
    ]
    lines = [
        "# P8H Deterministic Backtest Report",
        "",
        f"- Backtest: `{result.backtest_id}`",
        f"- Status: **{result.status.value}**",
        f"- Output fingerprint: `{result.output_fingerprint}`",
        f"- Network calls: `{result.network_calls}`",
        f"- Submitted: `{str(result.submitted).lower()}`",
        "",
        "## Performance metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
    ]
    lines.extend(f"| {name} | {value} |" for name, value in metrics)
    lines.extend(["", "## Monthly returns", "", "| Month | Return |", "|---|---:|"])
    lines.extend(f"| {item.month} | {item.return_pct} |" for item in result.monthly_returns)
    lines.extend(
        [
            "",
            "## Top trades",
            "",
            "| Date | Symbol | Side | Quantity | Reason | Realized PnL |",
            "|---|---|---|---:|---|---:|",
        ]
    )
    lines.extend(
        f"| {item.date} | {item.symbol} | {item.side.value} | {item.quantity} | "
        f"{item.reason.value} | {item.realized_pnl_krw or 0} |"
        for item in result.top_trades
    )
    lines.extend(
        [
            "",
            "## Exit reason distribution",
            "",
            "| Exit reason | Count |",
            "|---|---:|",
        ]
    )
    if result.exit_reason_distribution:
        lines.extend(
            f"| {reason} | {count} |"
            for reason, count in result.exit_reason_distribution.items()
        )
    else:
        lines.append("| NONE | 0 |")
    lines.extend(["", "This report is fixture-only analysis evidence and grants no order permission.", ""])
    return "\n".join(lines)
