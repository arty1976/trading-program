"""Secret-safe JSON and Markdown reporting for P8J walk-forward evidence."""

from __future__ import annotations

from typing import Any

from backend.backtest.walkforward_models import (
    WalkForwardEvidence,
    assert_walkforward_safe,
)


def export_walkforward_json(evidence: WalkForwardEvidence) -> dict[str, Any]:
    assert_walkforward_safe(evidence)
    return {"walkforward_evidence": evidence.model_dump(mode="json")}


def render_walkforward_markdown(evidence: WalkForwardEvidence) -> str:
    assert_walkforward_safe(evidence)
    lines = [
        "# P8J Walk-Forward / Parameter Sensitivity Report",
        "",
        f"- Walk-forward: `{evidence.walkforward_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Split mode: `{evidence.split_mode.value}`",
        f"- Valid splits: `{evidence.valid_split_count}`",
        f"- Mean / median OOS Sharpe: `{evidence.mean_oos_sharpe}` / `{evidence.median_oos_sharpe}`",
        f"- OOS positive split ratio: `{evidence.oos_positive_split_ratio}`",
        f"- Mean Sharpe degradation: `{evidence.mean_sharpe_degradation_pct}`",
        f"- Fragile axes: `{evidence.fragile_axis_count}`",
        f"- Output fingerprint: `{evidence.output_fingerprint}`",
        f"- Network calls: `{evidence.network_calls}`",
        f"- Submitted: `{str(evidence.submitted).lower()}`",
        "",
        "## Walk-forward splits",
        "",
        "| Split | Train | Test | IS Sharpe | OOS Sharpe | Degradation | OOS+ | Rank IC (OOS) |",
        "|---:|---|---|---:|---:|---:|:---:|---:|",
    ]
    lines.extend(
        f"| {split.split_index} | {split.train_start}→{split.train_end} | "
        f"{split.test_start}→{split.test_end} | {split.train_metrics.sharpe} | "
        f"{split.test_metrics.sharpe} | {split.sharpe_degradation_pct} | "
        f"{str(split.oos_positive).lower()} | {split.test_metrics.rank_ic} |"
        for split in evidence.splits
    )
    lines.extend(
        [
            "",
            "## Parameter sensitivity",
            "",
            "| Parameter | Sharpe range | Return range | Monotonic | Fragile | Reason |",
            "|---|---:|---:|:---:|:---:|---|",
        ]
    )
    lines.extend(
        f"| {axis.parameter_name} | {axis.sharpe_range} | {axis.total_return_range} | "
        f"{str(axis.monotonic_sharpe).lower()} | {str(axis.fragile).lower()} | "
        f"{axis.fragile_reason or 'NONE'} |"
        for axis in evidence.sensitivity_axes
    )
    lines.extend(
        [
            "",
            "## Judgment",
            "",
            f"- Reason codes: {', '.join(evidence.reason_codes)}",
            f"- Missing inputs: {', '.join(evidence.missing_inputs) or 'NONE'}",
            "",
            "This report is fixture-only robustness evidence and grants no order permission.",
            "",
        ]
    )
    return "\n".join(lines)
