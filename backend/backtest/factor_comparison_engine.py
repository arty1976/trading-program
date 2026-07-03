"""Deterministic paired multi-seed factor scoring comparison engine for P8K."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    composite_rank_ic,
    factor_raw_rank_ic,
    factor_scoring_policy_fingerprint,
    score_dataset,
)
from backend.backtest.synthetic_data import (
    MultiFactorDataset,
    generate_multifactor_dataset,
)
from backend.backtest.walkforward_engine import run_walk_forward
from backend.backtest.walkforward_models import (
    WalkForwardConfig,
    WalkForwardEvidence,
    WalkForwardStatus,
)
from backend.backtest.factor_comparison_models import (
    ComparisonStatus,
    FactorComparisonConfig,
    FactorIcRow,
    FactorScoringComparisonEvidence,
    SeedComparisonResult,
    factor_comparison_config_fingerprint,
    factor_comparison_evidence_fingerprint,
)


class FactorComparisonBuildError(RuntimeError):
    """Raised when P8K cannot produce trustworthy comparison evidence."""


def run_factor_comparison(
    config: FactorComparisonConfig, *, now: datetime
) -> FactorScoringComparisonEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise FactorComparisonBuildError("P8K_TIME_NOT_AWARE")

    config_fp = factor_comparison_config_fingerprint(config)
    baseline_fp = factor_scoring_policy_fingerprint(config.baseline_policy)
    improved_fp = factor_scoring_policy_fingerprint(config.improved_policy)

    missing_inputs: list[str] = []
    seed_results: list[SeedComparisonResult] = []
    ic_accumulator: dict[str, list[tuple[Decimal, int]]] = {}

    for seed in config.seeds:
        mf_config = config.multifactor_config.model_copy(
            update={"seed": seed, "dataset_fingerprint": None}
        )
        mf = generate_multifactor_dataset(mf_config)
        for name, value in factor_raw_rank_ic(mf).items():
            ic_accumulator.setdefault(name, []).append(value)

        baseline_scored = score_dataset(config.baseline_policy, mf)
        improved_scored = score_dataset(config.improved_policy, mf)
        baseline_wf = _run_walkforward(config, seed, baseline_scored, "baseline", now=now)
        improved_wf = _run_walkforward(config, seed, improved_scored, "improved", now=now)
        if baseline_wf.status is WalkForwardStatus.FAIL or improved_wf.status is WalkForwardStatus.FAIL:
            missing_inputs.append(f"SEED_{seed}_WALKFORWARD_FAIL")

        baseline_ic = composite_rank_ic(baseline_scored)[0]
        improved_ic = composite_rank_ic(improved_scored)[0]
        oos_sharpe_delta = improved_wf.mean_oos_sharpe - baseline_wf.mean_oos_sharpe
        rank_ic_delta = improved_ic - baseline_ic
        judged = _seed_improved(
            config,
            oos_sharpe_delta=oos_sharpe_delta,
            baseline_oos_positive=baseline_wf.oos_positive_split_ratio,
            improved_oos_positive=improved_wf.oos_positive_split_ratio,
            baseline_fragile=baseline_wf.fragile_axis_count,
            improved_fragile=improved_wf.fragile_axis_count,
            rank_ic_delta=rank_ic_delta,
        )
        seed_results.append(
            SeedComparisonResult(
                seed=seed,
                dataset_fingerprint=mf.dataset_fingerprint,
                baseline_walkforward_id=baseline_wf.walkforward_id,
                improved_walkforward_id=improved_wf.walkforward_id,
                baseline_mean_oos_sharpe=baseline_wf.mean_oos_sharpe,
                improved_mean_oos_sharpe=improved_wf.mean_oos_sharpe,
                oos_sharpe_delta=oos_sharpe_delta,
                baseline_oos_positive_ratio=baseline_wf.oos_positive_split_ratio,
                improved_oos_positive_ratio=improved_wf.oos_positive_split_ratio,
                baseline_fragile_axis_count=baseline_wf.fragile_axis_count,
                improved_fragile_axis_count=improved_wf.fragile_axis_count,
                baseline_composite_rank_ic=baseline_ic,
                improved_composite_rank_ic=improved_ic,
                rank_ic_delta=rank_ic_delta,
                improved=judged,
            )
        )

    factor_ic_table = _build_ic_table(config, ic_accumulator)
    seed_count = len(seed_results)
    improved_seed_count = sum(item.improved for item in seed_results)
    improved_ratio = (
        _q(Decimal(improved_seed_count) / Decimal(seed_count)) if seed_count else Decimal("0")
    )
    mean_sharpe_delta = (
        _q(sum((item.oos_sharpe_delta for item in seed_results), Decimal("0")) / Decimal(seed_count))
        if seed_count
        else Decimal("0")
    )
    mean_ic_delta = (
        _q(sum((item.rank_ic_delta for item in seed_results), Decimal("0")) / Decimal(seed_count))
        if seed_count
        else Decimal("0")
    )

    status, reason_codes = _judge(
        config,
        seed_count=seed_count,
        missing_inputs=missing_inputs,
        improved_ratio=improved_ratio,
    )

    payload = {
        "status": status.value,
        "config_fingerprint": config_fp,
        "baseline_policy_fingerprint": baseline_fp,
        "improved_policy_fingerprint": improved_fp,
        "improved_policy": config.improved_policy,
        "dataset_config_fingerprint": _dataset_config_fingerprint(config),
        "seed_results": seed_results,
        "factor_ic_table": factor_ic_table,
        "seed_count": seed_count,
        "improved_seed_count": improved_seed_count,
        "improved_seed_ratio": improved_ratio,
        "mean_oos_sharpe_delta": mean_sharpe_delta,
        "mean_rank_ic_delta": mean_ic_delta,
        "reason_codes": _normalize_codes(reason_codes),
        "missing_inputs": _normalize_codes(missing_inputs),
        "next_step_recommendation": "P8L_PRODUCTION_ADOPTION_REVIEW_ONLY",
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
    fingerprint = factor_comparison_evidence_fingerprint(payload)
    return FactorScoringComparisonEvidence(
        comparison_id="FSC-" + fingerprint[:24],
        generated_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def _run_walkforward(
    config: FactorComparisonConfig,
    seed: int,
    scored,
    label: str,
    *,
    now: datetime,
) -> WalkForwardEvidence:
    template = config.walkforward_template
    wf_config = WalkForwardConfig(
        walkforward_id=f"{config.comparison_id}-{label}-s{seed}",
        seed=seed,
        dataset_config=config.multifactor_config.model_copy(
            update={"seed": seed, "dataset_fingerprint": None}
        ).as_base(),
        base_backtest_config=config.base_backtest_config,
        split_mode=template.split_mode,
        train_days=template.train_days,
        test_days=template.test_days,
        step_days=template.step_days,
        min_splits=template.min_splits,
        thresholds=template.thresholds,
        sensitivity_parameters=list(template.sensitivity_parameters),
        sensitivity_grid_points=template.sensitivity_grid_points,
    )
    return run_walk_forward(wf_config, now=now, dataset=scored)


def _seed_improved(
    config: FactorComparisonConfig,
    *,
    oos_sharpe_delta: Decimal,
    baseline_oos_positive: Decimal,
    improved_oos_positive: Decimal,
    baseline_fragile: int,
    improved_fragile: int,
    rank_ic_delta: Decimal,
) -> bool:
    judgment = config.judgment
    if oos_sharpe_delta < judgment.min_oos_sharpe_delta:
        return False
    if judgment.require_no_worse_oos_positive_ratio and improved_oos_positive < baseline_oos_positive:
        return False
    if judgment.require_no_more_fragile_axes and improved_fragile > baseline_fragile:
        return False
    if rank_ic_delta < judgment.min_rank_ic_delta:
        return False
    # Require at least one strictly positive improvement so an identical policy
    # (all-zero deltas) is never counted as an improvement.
    return oos_sharpe_delta > 0 or rank_ic_delta > 0


def _build_ic_table(
    config: FactorComparisonConfig,
    accumulator: dict[str, list[tuple[Decimal, int]]],
) -> list[FactorIcRow]:
    rows: list[FactorIcRow] = []
    for name in sorted(accumulator):
        values = accumulator[name]
        mean_ic = _q(sum((ic for ic, _ in values), Decimal("0")) / Decimal(len(values)))
        valid_days = sum(days for _, days in values)
        rows.append(
            FactorIcRow(
                factor_name=name,
                mean_rank_ic=mean_ic,
                baseline_weight=config.baseline_policy.factor_weights.get(name, Decimal("0")),
                improved_weight=config.improved_policy.factor_weights.get(name, Decimal("0")),
                valid_days=valid_days,
            )
        )
    return rows


def _judge(
    config: FactorComparisonConfig,
    *,
    seed_count: int,
    missing_inputs: list[str],
    improved_ratio: Decimal,
) -> tuple[ComparisonStatus, list[str]]:
    base = ["P8K_FACTOR_COMPARISON", "P8K_FIXTURE_ONLY", "P8K_NO_SUBMIT"]
    if seed_count < 2:
        return ComparisonStatus.FAIL, base + ["P8K_INSUFFICIENT_SEEDS"]
    if missing_inputs:
        return ComparisonStatus.FAIL, base + ["P8K_DATASET_INCOMPLETE"]
    if improved_ratio < config.judgment.min_improved_seed_ratio:
        return ComparisonStatus.NOT_IMPROVED, base + ["P8K_INSUFFICIENT_IMPROVED_SEEDS"]
    return ComparisonStatus.IMPROVED, base + ["P8K_IMPROVEMENT_CRITERIA_MET"]


def _dataset_config_fingerprint(config: FactorComparisonConfig) -> str:
    from backend.backtest.synthetic_data import multifactor_data_config_fingerprint

    return multifactor_data_config_fingerprint(
        config.multifactor_config.model_copy(update={"dataset_fingerprint": None})
    )


def _normalize_codes(value: list[str]) -> list[str]:
    return sorted({item.strip().upper() for item in value if item.strip()})


def _q(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.00000001"))
