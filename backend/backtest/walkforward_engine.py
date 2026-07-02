"""Deterministic fixture-only P8J walk-forward and sensitivity engine."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from statistics import median

from backend.backtest.engine import BacktestEngine, BacktestInputs
from backend.backtest.metrics import calculate_rank_ic
from backend.backtest.models import BacktestConfig, BacktestResult, DailyBar
from backend.backtest.sensitivity import run_sensitivity_axis
from backend.backtest.synthetic_data import SyntheticDataset, generate_synthetic_dataset
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.backtest.walkforward_models import (
    SensitivityAxis,
    SplitMetrics,
    SplitMode,
    WalkForwardConfig,
    WalkForwardEvidence,
    WalkForwardSplit,
    WalkForwardStatus,
    walkforward_config_fingerprint,
    walkforward_evidence_fingerprint,
)


class WalkForwardBuildError(RuntimeError):
    """Raised when P8J cannot produce trustworthy walk-forward evidence."""


def compute_split_ranges(
    date_count: int,
    mode: SplitMode,
    *,
    train_days: int,
    test_days: int,
    step_days: int,
) -> list[tuple[int, int, int, int]]:
    """Return (train_start, train_end, test_start, test_end) index tuples (end exclusive)."""
    ranges: list[tuple[int, int, int, int]] = []
    index = 0
    while True:
        if mode is SplitMode.ROLLING:
            train_start = index * step_days
            train_end = train_start + train_days
        else:  # ANCHORED
            train_start = 0
            train_end = train_days + index * step_days
        test_start = train_end
        test_end = test_start + test_days
        if test_end > date_count:
            break
        ranges.append((train_start, train_end, test_start, test_end))
        index += 1
    return ranges


def run_walk_forward(
    config: WalkForwardConfig,
    *,
    now: datetime,
    dataset: SyntheticDataset | None = None,
) -> WalkForwardEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise WalkForwardBuildError("P8J_TIME_NOT_AWARE")
    dataset = dataset or generate_synthetic_dataset(config.dataset_config)
    config_fp = walkforward_config_fingerprint(config)

    by_date: dict[date, list[DailyBar]] = {}
    for bar in dataset.bars:
        by_date.setdefault(bar.date, []).append(bar)
    dates = sorted(by_date)

    missing_inputs: list[str] = []
    if not dataset.bars:
        missing_inputs.append("EMPTY_DATASET")

    ranges = compute_split_ranges(
        len(dates),
        config.split_mode,
        train_days=config.train_days,
        test_days=config.test_days,
        step_days=config.step_days,
    )

    engine = BacktestEngine()
    splits: list[WalkForwardSplit] = []
    for split_index, (t0, t1, s0, s1) in enumerate(ranges):
        train_dates = dates[t0:t1]
        test_dates = dates[s0:s1]
        train_result, train_metrics = _run_window(
            engine, config.base_backtest_config, by_date, train_dates,
            backtest_id=f"{config.walkforward_id}-s{split_index}-train",
        )
        test_result, test_metrics = _run_window(
            engine, config.base_backtest_config, by_date, test_dates,
            backtest_id=f"{config.walkforward_id}-s{split_index}-test",
        )
        splits.append(
            WalkForwardSplit(
                split_index=split_index,
                train_start=train_dates[0],
                train_end=train_dates[-1],
                test_start=test_dates[0],
                test_end=test_dates[-1],
                train_result_fingerprint=train_result.output_fingerprint,
                test_result_fingerprint=test_result.output_fingerprint,
                train_metrics=train_metrics,
                test_metrics=test_metrics,
                sharpe_degradation_pct=_degradation(
                    train_metrics.sharpe, test_metrics.sharpe
                ),
                return_delta=test_metrics.total_return_pct - train_metrics.total_return_pct,
                mdd_delta=test_metrics.max_drawdown - train_metrics.max_drawdown,
                oos_positive=test_metrics.total_return_pct > 0,
            )
        )

    sensitivity_axes = _run_sensitivity(config, dataset, dates)
    fragile_axes = [axis.parameter_name for axis in sensitivity_axes if axis.fragile]

    valid_split_count = len(splits)
    if valid_split_count:
        oos_sharpes = [split.test_metrics.sharpe for split in splits]
        mean_oos_sharpe = _quantize(sum(oos_sharpes) / len(oos_sharpes))
        median_oos_sharpe = _quantize(Decimal(str(median(float(v) for v in oos_sharpes))))
        oos_positive_ratio = _quantize(
            Decimal(sum(1 for split in splits if split.oos_positive)) / Decimal(valid_split_count)
        )
        mean_degradation = _quantize(
            sum((split.sharpe_degradation_pct for split in splits), Decimal("0"))
            / Decimal(valid_split_count)
        )
    else:
        mean_oos_sharpe = median_oos_sharpe = oos_positive_ratio = mean_degradation = Decimal("0")

    status, reason_codes = _judge(
        config,
        valid_split_count=valid_split_count,
        missing_inputs=missing_inputs,
        mean_oos_sharpe=mean_oos_sharpe,
        oos_positive_ratio=oos_positive_ratio,
        mean_degradation=mean_degradation,
        fragile_axes=fragile_axes,
    )

    payload = {
        "status": status.value,
        "config_fingerprint": config_fp,
        "dataset_fingerprint": dataset.dataset_fingerprint,
        "split_mode": config.split_mode.value,
        "splits": splits,
        "sensitivity_axes": sensitivity_axes,
        "valid_split_count": valid_split_count,
        "mean_oos_sharpe": mean_oos_sharpe,
        "median_oos_sharpe": median_oos_sharpe,
        "oos_positive_split_ratio": oos_positive_ratio,
        "mean_sharpe_degradation_pct": mean_degradation,
        "fragile_axis_count": len(fragile_axes),
        "fragile_axes": sorted(fragile_axes),
        "reason_codes": _normalize_codes(reason_codes),
        "missing_inputs": _normalize_codes(missing_inputs),
        "next_step_recommendation": "P8I_PERSISTENCE_REVIEW_ONLY",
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
    fingerprint = walkforward_evidence_fingerprint(payload)
    return WalkForwardEvidence(
        walkforward_id="WFR-" + fingerprint[:24],
        generated_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def _run_window(
    engine: BacktestEngine,
    base_config: BacktestConfig,
    by_date: dict[date, list[DailyBar]],
    window_dates: list[date],
    *,
    backtest_id: str,
) -> tuple[BacktestResult, SplitMetrics]:
    bars = tuple(
        bar for day in window_dates for bar in sorted(by_date[day], key=lambda b: b.symbol)
    )
    inputs = BacktestInputs(
        bars, paper_fingerprint([bar.model_dump(mode="json") for bar in bars])
    )
    config = base_config.model_copy(
        update={
            "backtest_id": backtest_id,
            "start_date": window_dates[0],
            "end_date": window_dates[-1],
            "output_fingerprint": None,
        }
    )
    result = engine.run(config, inputs)
    rank_ic, valid_days = _window_rank_ic(bars)
    metrics = SplitMetrics(
        total_return_pct=result.total_return_pct,
        cagr=result.cagr,
        sharpe=result.sharpe,
        sortino=result.sortino,
        max_drawdown=result.max_drawdown,
        turnover=result.turnover,
        win_rate=result.win_rate,
        rank_ic=rank_ic,
        valid_ic_days=valid_days,
        trade_count=result.trade_count,
    )
    return result, metrics


def _window_rank_ic(bars: tuple[DailyBar, ...]) -> tuple[Decimal, int]:
    factor_observations: dict[date, dict[str, Decimal]] = {}
    close_prices: dict[date, dict[str, Decimal]] = {}
    for bar in bars:
        if bar.factor_score is not None:
            factor_observations.setdefault(bar.date, {})[bar.symbol] = bar.factor_score
            close_prices.setdefault(bar.date, {})[bar.symbol] = bar.close_krw
    return calculate_rank_ic(factor_observations, close_prices)


def _run_sensitivity(
    config: WalkForwardConfig, dataset: SyntheticDataset, dates: list[date]
) -> list[SensitivityAxis]:
    if not dates:
        return []
    base_config = config.base_backtest_config.model_copy(
        update={
            "backtest_id": f"{config.walkforward_id}-sens",
            "start_date": dates[0],
            "end_date": dates[-1],
            "output_fingerprint": None,
        }
    )
    axes: list[SensitivityAxis] = []
    for name in config.sensitivity_parameters:
        axes.append(
            run_sensitivity_axis(
                base_config,
                dataset,
                name,
                grid_points=config.sensitivity_grid_points,
                fragile_return_threshold=config.thresholds.fragile_return_threshold,
            )
        )
    return axes


def _degradation(train_sharpe: Decimal, test_sharpe: Decimal) -> Decimal:
    if train_sharpe <= 0:
        return Decimal("0")
    return _quantize(Decimal("1") - (test_sharpe / train_sharpe))


def _judge(
    config: WalkForwardConfig,
    *,
    valid_split_count: int,
    missing_inputs: list[str],
    mean_oos_sharpe: Decimal,
    oos_positive_ratio: Decimal,
    mean_degradation: Decimal,
    fragile_axes: list[str],
) -> tuple[WalkForwardStatus, list[str]]:
    base = ["P8J_WALKFORWARD_EVIDENCE", "P8J_FIXTURE_ONLY", "P8J_NO_SUBMIT"]
    if missing_inputs:
        return WalkForwardStatus.FAIL, base + ["P8J_DATASET_INCOMPLETE"]
    if valid_split_count < config.min_splits:
        return WalkForwardStatus.FAIL, base + ["P8J_INSUFFICIENT_SPLITS"]
    thresholds = config.thresholds
    fragile_reasons: list[str] = []
    if oos_positive_ratio < thresholds.min_oos_positive_split_ratio:
        fragile_reasons.append("P8J_OOS_INCONSISTENT")
    if mean_degradation > thresholds.max_sharpe_degradation_pct:
        fragile_reasons.append("P8J_SHARPE_DEGRADATION")
    if mean_oos_sharpe < thresholds.min_oos_sharpe:
        fragile_reasons.append("P8J_WEAK_OOS_SHARPE")
    if fragile_axes:
        fragile_reasons.append("P8J_PARAMETER_FRAGILE")
    if fragile_reasons:
        return WalkForwardStatus.FRAGILE, base + fragile_reasons
    return WalkForwardStatus.ROBUST, base + ["P8J_ROBUSTNESS_CRITERIA_MET"]


def _normalize_codes(value: list[str]) -> list[str]:
    return sorted({item.strip().upper() for item in value if item.strip()})


def _quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.00000001"))
