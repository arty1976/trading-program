"""P8S secret-safe JSON/Markdown exports for stored candidate canary executions."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_canary_execution_contracts import (
    assert_candidate_canary_execution_safe,
)
from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    StoredCandidateCanaryExecution,
)


class CandidateCanaryExecutionExportError(RuntimeError):
    """Raised when P8S export payloads are unsafe."""


def export_stored_candidate_canary_execution_json(
    stored: StoredCandidateCanaryExecution,
) -> dict[str, Any]:
    try:
        assert_candidate_canary_execution_safe(stored.evidence)
    except Exception as exc:
        raise CandidateCanaryExecutionExportError("P8S_EXPORT_UNSAFE") from exc
    payload = export_candidate_canary_execution_json(stored.evidence)
    payload["candidate_canary_execution_persistence"] = {
        "evidence_status": stored.evidence_status.value,
        "ranking_application_blocked": True,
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
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_candidate_canary_execution_markdown(
    stored: StoredCandidateCanaryExecution,
) -> str:
    export_stored_candidate_canary_execution_json(stored)
    evidence = stored.evidence
    lines = [
        "# P8S Candidate Canary Execution Persistence Review",
        "",
        f"- Execution: `{evidence.execution_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Source plan: `{evidence.source_plan_id}`",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        f"- Window: `{evidence.start_date}` → `{evidence.end_date}` "
        f"({evidence.observation_day_count} days)",
        f"- Breach days: `{evidence.breach_day_count}/"
        f"{evidence.observation_day_count}` "
        f"(ratio `{evidence.breach_day_ratio}`)",
        f"- Replay parity failures: `{evidence.replay_parity_failure_count}`",
        f"- Worst top-N overlap: `{evidence.worst_top_n_overlap_ratio}`",
        f"- Worst rank Δ: `{evidence.worst_rank_delta}`",
        f"- Network calls: `{evidence.network_calls}`",
        f"- Submitted: `{str(evidence.submitted).lower()}`",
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
    lines.extend(
        [
            "",
            "## Daily observations",
            "",
            "| Date | Overlap | Drift | Mean rank Δ | Max rank Δ | "
            "Replay | Breach |",
            "|---|---:|---:|---:|---:|---|---|",
        ]
    )
    lines.extend(
        f"| {o.as_of_date} | {o.top_n_overlap_ratio} | {o.top_n_drift_ratio} | "
        f"{o.mean_rank_delta} | {o.max_rank_delta} | "
        f"{str(o.replay_parity_passed).lower()} | "
        f"{str(o.breach_detected).lower()} |"
        for o in evidence.daily_observations
    )
    lines.extend(
        [
            "",
            "## Aggregate rollback rules",
            "",
            "| Rule | Metric | Evaluations | Breaches | Breach day ratio |",
            "|---|---|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {r.rule_id} | {r.metric} | {r.evaluation_count} | "
        f"{r.breach_count} | {r.breach_day_ratio} |"
        for r in evidence.aggregate_rollback_rule_summary
    )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "CANARY_REVIEW_CANDIDATE does NOT grant candidate ranking "
            "replacement authority. Ranking application stays blocked. "
            "This report is analysis-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
