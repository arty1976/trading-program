"""P8P secret-safe JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    assert_candidate_shadow_multiday_payload_safe,
    assert_candidate_shadow_multiday_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
)


def export_candidate_shadow_multiday_json(
    evidence: CandidateShadowMultidayEvidence,
) -> dict[str, Any]:
    assert_candidate_shadow_multiday_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "candidate_shadow_multiday_aggregation": evidence.model_dump(mode="json"),
    }
    assert_candidate_shadow_multiday_payload_safe(payload)
    return payload


def render_candidate_shadow_multiday_markdown(
    evidence: CandidateShadowMultidayEvidence,
) -> str:
    export_candidate_shadow_multiday_json(evidence)
    lines = [
        "# P8P Multi-Day Candidate Shadow Rollout Aggregation",
        "",
        f"- Aggregation: `{evidence.aggregation_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Window: `{evidence.start_date}` to `{evidence.end_date}`",
        f"- Validation / rollout-candidate days: `{evidence.validation_day_count}` / `{evidence.rollout_candidate_day_count}`",
        f"- Rollout-candidate ratio: `{evidence.rollout_candidate_ratio}`",
        f"- Mean / worst top-N overlap: `{evidence.mean_top_n_overlap_ratio}` / `{evidence.worst_top_n_overlap_ratio}`",
        f"- Mean / worst rank delta: `{evidence.mean_rank_delta}` / `{evidence.worst_rank_delta}`",
        f"- Mean / worst score delta: `{evidence.mean_score_delta}` / `{evidence.worst_score_delta}`",
        f"- Sector-shift / churn / outlier ratios: `{evidence.sector_shift_days_ratio}` / `{evidence.churn_ratio}` / `{evidence.outlier_day_ratio}`",
        "- Candidate ranking apply allowed: false",
        "- Target weight generation allowed: false",
        "- Order intent / paper order / OMS draft generation allowed: false",
        "- Network calls: 0",
        "",
        "## Daily rollups",
        "",
        "| Date | Validation | Rollout status | Overlap | Mean rank Δ | Churn | Outlier |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    lines.extend(
        f"| {item.as_of_date} | {item.shadow_validation_id} | {item.rollout_status.value} | "
        f"{item.top_n_overlap_ratio} | {item.mean_abs_rank_delta} | {item.churn_ratio} | "
        f"{str(item.is_outlier_day).lower()} |"
        for item in evidence.daily_rollups
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{reason}`" for reason in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            "This evidence is review-only and grants no ranking, target, order, OMS, or KIS authority.",
            "",
        ]
    )
    return "\n".join(lines)
