"""P8Y secret-safe JSON/Markdown exports for stored monitoring summaries."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_monitoring_safe,
)
from backend.portfolio.factor_candidate_daily_capture_export import (
    export_daily_capture_monitoring_json,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    StoredDailyMonitoringSummary,
)


class CandidateDailyMonitoringExportError(RuntimeError):
    """Raised when P8Y export payloads are unsafe."""


def export_stored_daily_monitoring_json(
    stored: StoredDailyMonitoringSummary,
) -> dict[str, Any]:
    try:
        assert_daily_capture_monitoring_safe(stored.summary)
    except Exception as exc:
        raise CandidateDailyMonitoringExportError("P8Y_EXPORT_UNSAFE") from exc
    payload = export_daily_capture_monitoring_json(stored.summary)
    payload["candidate_daily_monitoring_persistence"] = {
        "evidence_status": stored.evidence_status.value,
        "ranking_replacement_blocked": True,
        "rollback_execution_blocked": True,
        "review_count": len(stored.reviews),
        "reviews": [
            {
                "review_id": r.review_id,
                "operator_name": r.operator_name,
                "decision": r.decision.value,
                "reason": r.reason,
                "reviewed_at": r.reviewed_at.isoformat(),
            }
            for r in stored.reviews
        ],
        "rollback_review_candidates": [
            {
                "candidate_id": c.candidate_id,
                "activation_transition_id": c.activation_transition_id,
                "adoption_id": c.adoption_id,
                "source_gate_id": c.source_gate_id,
                "escalation_review_id": c.escalation_review_id,
                "operator_name": c.operator_name,
                "trigger_monitoring_status": c.trigger_monitoring_status.value,
                "proposed_action": c.proposed_action,
                "from_state": c.from_state,
                "to_state": c.to_state,
                "rollback_execution_allowed": c.rollback_execution_allowed,
                "executed": c.executed,
                "generated_at": c.generated_at.isoformat(),
            }
            for c in stored.rollback_candidates
        ],
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_daily_monitoring_markdown(
    stored: StoredDailyMonitoringSummary,
) -> str:
    export_stored_daily_monitoring_json(stored)
    summary = stored.summary
    lines = [
        "# P8Y Candidate Daily Monitoring Persistence Review",
        "",
        f"- Summary: `{summary.summary_id}`",
        f"- Run mode: **{summary.run_mode.value}**",
        f"- Monitoring status: **{summary.monitoring_status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Activation transition: `{summary.activation_transition_id or 'NONE'}`",
        f"- Adoption: `{summary.adoption_id or 'NONE'}`",
        f"- Shadow active: `{str(summary.shadow_active).lower()}`",
        f"- Window: `{summary.plan_start_date}` → `{summary.plan_end_date}` "
        f"({summary.expected_day_count} days)",
        f"- Breach / missing / failed / shadow-inactive: "
        f"`{summary.breach_count}` / `{summary.missing_count}` / "
        f"`{summary.failed_count}` / `{summary.shadow_inactive_count}`",
        f"- Network calls: `{summary.network_calls}`",
        f"- Submitted: `{str(summary.submitted).lower()}`",
        "",
        "## Reviews",
        "",
    ]
    if stored.reviews:
        for review in stored.reviews:
            lines.append(
                f"- `{review.review_id}`: **{review.decision.value}** "
                f"by {review.operator_name} — {review.reason}"
            )
    else:
        lines.append("- No reviews yet")
    lines.extend(["", "## Daily entries", "", "| Date | Status | Reason | Detail |", "|---|---|---|---|"])
    lines.extend(
        f"| {e.as_of_date} | {e.status.value} | {e.reason_code} | {e.detail or ''} |"
        for e in summary.entries
    )
    lines.extend(
        [
            "",
            "## Incidents",
            "",
            "| Date | Type | Reason | Detail |",
            "|---|---|---|---|",
        ]
    )
    incidents = [
        e
        for e in summary.entries
        if e.status.value in ("BREACH_FLAGGED", "MISSING", "FAILED", "SHADOW_INACTIVE")
    ]
    if incidents:
        lines.extend(
            f"| {e.as_of_date} | {e.status.value} | {e.reason_code} | {e.detail or ''} |"
            for e in incidents
        )
    else:
        lines.append("| — | — | — | No incidents |")
    lines.extend(
        [
            "",
            "## P8U rollback review candidates",
            "",
            "| Candidate | Action | From → To | Trigger | Operator |",
            "|---|---|---|---|---|",
        ]
    )
    if stored.rollback_candidates:
        lines.extend(
            f"| `{c.candidate_id}` | {c.proposed_action} | "
            f"{c.from_state} → {c.to_state} | {c.trigger_monitoring_status.value} | "
            f"{c.operator_name} |"
            for c in stored.rollback_candidates
        )
    else:
        lines.append("| — | — | — | — | No candidates |")
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(summary.reason_codes)}",
            "",
            "A ROLLBACK_REVIEW_CANDIDATE only PROPOSES that an operator run the "
            "P8U REQUEST_ROLLBACK action. P8Y never executes a rollback, never "
            "applies the P8U transition, and never replaces the production P5C "
            "candidate ranking. This report is analysis-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
