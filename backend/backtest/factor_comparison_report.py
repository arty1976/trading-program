"""Secret-safe JSON and Markdown reporting for P8K factor comparison evidence."""

from __future__ import annotations

from typing import Any

from backend.backtest.factor_comparison_models import (
    FactorScoringComparisonEvidence,
    assert_factor_comparison_safe,
)


def export_factor_comparison_json(
    evidence: FactorScoringComparisonEvidence,
) -> dict[str, Any]:
    assert_factor_comparison_safe(evidence)
    return {"factor_comparison_evidence": evidence.model_dump(mode="json")}


def render_factor_comparison_markdown(
    evidence: FactorScoringComparisonEvidence,
) -> str:
    lines = [
        "# P8K Factor Scoring Improvement Report",
        "",
        f"- Comparison: `{evidence.comparison_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Seeds: `{evidence.seed_count}` / improved seeds: `{evidence.improved_seed_count}` "
        f"(ratio `{evidence.improved_seed_ratio}`)",
        f"- Mean OOS Sharpe delta: `{evidence.mean_oos_sharpe_delta}`",
        f"- Mean rank IC delta: `{evidence.mean_rank_ic_delta}`",
        f"- Baseline / improved policy fingerprint: `{evidence.baseline_policy_fingerprint}` / "
        f"`{evidence.improved_policy_fingerprint}`",
        f"- Output fingerprint: `{evidence.output_fingerprint}`",
        f"- Network calls: `{evidence.network_calls}`",
        f"- Submitted: `{str(evidence.submitted).lower()}`",
        "",
        "## Per-seed comparison",
        "",
        "| Seed | OOS Sharpe delta | Rank IC delta | Improved |",
        "|---:|---:|---:|:---:|",
    ]
    lines.extend(
        f"| {item.seed} | {item.oos_sharpe_delta} | {item.rank_ic_delta} | "
        f"{str(item.improved).lower()} |"
        for item in evidence.seed_results
    )
    lines.extend(
        [
            "",
            "## Factor rank IC and weights",
            "",
            "| Factor | Mean rank IC | Baseline weight | Improved weight |",
            "|---|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {row.factor_name} | {row.mean_rank_ic} | {row.baseline_weight} | "
        f"{row.improved_weight} |"
        for row in evidence.factor_ic_table
    )
    lines.extend(
        [
            "",
            "## Judgment",
            "",
            f"- Reason codes: {', '.join(evidence.reason_codes)}",
            f"- Missing inputs: {', '.join(evidence.missing_inputs) or 'NONE'}",
            "",
            "This report is fixture-only factor-research evidence and grants no order permission.",
            "",
        ]
    )
    return "\n".join(lines)
