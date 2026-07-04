"""P8Q secret-safe candidate canary JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
    assert_candidate_scoring_canary_safe,
)
from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
)


def export_candidate_scoring_canary_json(
    evidence: CandidateScoringCanaryPlanEvidence,
) -> dict[str, Any]:
    assert_candidate_scoring_canary_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "candidate_scoring_canary_plan": evidence.model_dump(mode="json"),
    }
    assert_candidate_scoring_canary_payload_safe(payload)
    return payload


def render_candidate_scoring_canary_markdown(
    evidence: CandidateScoringCanaryPlanEvidence,
) -> str:
    export_candidate_scoring_canary_json(evidence)
    lines = [
        "# P8Q Candidate Scoring Canary / Rollback Design",
        "",
        f"- Plan: `{evidence.plan_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- P8P source: `{evidence.source_aggregation_id}` / `{evidence.source_status}`",
        f"- Canary mode: **{evidence.canary_mode.value}**",
        f"- Canary window: `{evidence.canary_start_date}` to `{evidence.canary_end_date}`",
        f"- Planned dual run: `{str(evidence.planned_dual_run_enabled).lower()}`",
        "- Candidate ranking replacement allowed: false",
        "- Target weight replacement allowed: false",
        "- Order intent / paper order / OMS draft allowed: false",
        "- Network calls: 0",
        "",
        "## Rollback rules",
        "",
        "| Metric | Condition | Threshold | Action | Severity |",
        "|---|---|---:|---|---|",
    ]
    lines.extend(
        f"| {rule.metric} | {rule.operator.value} | {rule.threshold} | "
        f"{rule.action.value} | {rule.severity.value} |"
        for rule in evidence.rollback_rules
    )
    for title, values in (
        ("Final safety gate", evidence.final_safety_gate_checks),
        ("Audit requirements", evidence.audit_requirements),
        ("Approval requirements", evidence.approval_requirements),
        ("Reason codes", evidence.reason_codes),
    ):
        lines.extend(["", f"## {title}", ""])
        lines.extend(f"- `{item}`" for item in values)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            "This is design evidence only and grants no ranking, target, order, OMS, or KIS authority.",
            "",
        ]
    )
    return "\n".join(lines)
