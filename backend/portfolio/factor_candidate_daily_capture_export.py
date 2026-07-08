"""P8X secret-safe operator daily monitoring summary exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_monitoring_safe,
    assert_daily_capture_payload_safe,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
)


def export_daily_capture_monitoring_json(
    summary: DailyCaptureMonitoringSummary,
) -> dict[str, Any]:
    assert_daily_capture_monitoring_safe(summary)
    payload = {
        "schema_version": summary.schema_version,
        "daily_capture_monitoring_summary": summary.model_dump(mode="json"),
        "candidate_selection_replacement_blocked": True,
        "ranking_replacement_blocked": True,
        "ranking_application_blocked": True,
    }
    assert_daily_capture_payload_safe(payload)
    return payload


def render_daily_capture_monitoring_markdown(
    summary: DailyCaptureMonitoringSummary,
) -> str:
    export_daily_capture_monitoring_json(summary)
    lines = [
        "# P8X Operator Daily Capture Monitoring Summary",
        "",
        f"- Summary: `{summary.summary_id}`",
        f"- Run mode: **{summary.run_mode.value}**",
        f"- Monitoring status: **{summary.monitoring_status.value}**",
        f"- Window: `{summary.plan_start_date.isoformat()}` → "
        f"`{summary.plan_end_date.isoformat()}` "
        f"({summary.expected_day_count} trading days)",
        f"- Activation transition: `{summary.activation_transition_id or 'NONE'}`",
        f"- Adoption: `{summary.adoption_id or 'NONE'}`",
        f"- Shadow active: `{str(summary.shadow_active).lower()}`",
        "",
        "## Counts",
        "",
        f"- Planned: `{summary.planned_count}`",
        f"- Captured: `{summary.captured_count}`",
        f"- Breach candidates: `{summary.breach_count}`",
        f"- Skipped (duplicate): `{summary.skipped_duplicate_count}`",
        f"- Missing engine output: `{summary.missing_count}`",
        f"- Shadow inactive: `{summary.shadow_inactive_count}`",
        f"- Failed: `{summary.failed_count}`",
        "",
        "## Trading days",
        "",
        "| Date | Status | Capture | Comparison | Reason |",
        "|---|---|---|---|---|",
    ]
    lines.extend(
        f"| {entry.as_of_date.isoformat()} | {entry.status.value} | "
        f"{entry.capture_id or '-'} | "
        f"{entry.comparison_status.value if entry.comparison_status else '-'} | "
        f"{entry.reason_code} |"
        for entry in summary.entries
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in summary.reason_codes)
    if summary.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in summary.missing_inputs)
    lines.extend(
        [
            "",
            "- Candidate selection replacement allowed: false",
            "- Adopted ranking authoritative: false",
            "- Ranking application / replacement allowed: false / false",
            f"- Network calls: `{summary.network_calls}`",
            "",
            "This summary only monitors the P8W dual-write captures into the P8V "
            "store. The production P5C candidate selection remains the legacy "
            "output; nothing here replaces the ranking or reaches an order path.",
            "",
        ]
    )
    return "\n".join(lines)
