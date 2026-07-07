"""P8V secret-safe dual-write record / comparison report exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_dualwrite_contracts import (
    assert_shadow_daily_comparison_safe,
    assert_shadow_dualwrite_payload_safe,
    assert_shadow_ranking_output_safe,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowDailyComparisonReport,
    ShadowRankingOutputRecord,
)


def export_shadow_ranking_output_json(
    record: ShadowRankingOutputRecord,
) -> dict[str, Any]:
    assert_shadow_ranking_output_safe(record)
    payload = {
        "schema_version": record.schema_version,
        "shadow_ranking_output": record.model_dump(mode="json"),
        "candidate_selection_replacement_blocked": True,
        "ranking_application_blocked": True,
    }
    assert_shadow_dualwrite_payload_safe(payload)
    return payload


def export_shadow_daily_comparison_json(
    report: ShadowDailyComparisonReport,
) -> dict[str, Any]:
    assert_shadow_daily_comparison_safe(report)
    payload = {
        "schema_version": report.schema_version,
        "shadow_daily_comparison_report": report.model_dump(mode="json"),
        "candidate_selection_replacement_blocked": True,
        "ranking_application_blocked": True,
        "rollback_execution_blocked": True,
    }
    assert_shadow_dualwrite_payload_safe(payload)
    return payload


def render_shadow_daily_comparison_markdown(
    report: ShadowDailyComparisonReport,
) -> str:
    export_shadow_daily_comparison_json(report)
    lines = [
        "# P8V Shadow Dual-Write Daily Comparison Report",
        "",
        f"- Report: `{report.report_id}`",
        f"- Status: **{report.status.value}**",
        f"- As of: `{report.as_of_date.isoformat()}`",
        f"- Activation transition: `{report.activation_transition_id}`",
        f"- Source promotion gate: `{report.source_gate_id or 'NONE'}`",
        f"- Adoption: `{report.adoption_id or 'NONE'}`",
        f"- Legacy record: `{report.legacy_record_id}`",
        f"- Adopted record: `{report.adopted_record_id}`",
        f"- Previous adopted record: `{report.previous_adopted_record_id or 'NONE'}`",
        "",
        "## Metrics",
        "",
        f"- Top-N ({report.policy.top_n}) overlap: `{report.top_n_overlap_ratio}`",
        f"- Top-N drift: `{report.top_n_drift_ratio}`",
        f"- Mean rank Δ: `{report.mean_rank_delta}`",
        f"- Max rank Δ: `{report.max_rank_delta}`",
        f"- Day-over-day churn: `{report.churn_ratio if report.churn_ratio is not None else 'N/A'}`",
        f"- Sector shift count: `{report.sector_shift_count}`",
        f"- Common / legacy-only / adopted-only: "
        f"`{report.common_symbol_count}` / `{report.legacy_only_count}` / "
        f"`{report.adopted_only_count}`",
        "",
        "## Breach candidates",
        "",
    ]
    if report.breach_reason_codes:
        lines.extend(f"- `{item}`" for item in report.breach_reason_codes)
    else:
        lines.append("- none")
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in report.reason_codes)
    if report.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in report.missing_inputs)
    lines.extend(
        [
            "",
            "- Candidate selection replacement allowed: false",
            "- Adopted ranking authoritative: false",
            "- Rollback execution allowed: false",
            f"- Network calls: `{report.network_calls}`",
            "",
            "A SHADOW_BREACH_CANDIDATE status is a review recommendation only. "
            "The legacy ranking remains authoritative; this report never replaces "
            "the production candidate selection and never executes a rollback.",
            "",
        ]
    )
    return "\n".join(lines)
