"""P8T secret-safe ranking rollout gate JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_gate_safe,
    assert_ranking_rollout_payload_safe,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


def export_candidate_ranking_rollout_json(
    evidence: CandidateRankingRolloutGateEvidence,
) -> dict[str, Any]:
    assert_ranking_rollout_gate_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "candidate_ranking_rollout_gate": evidence.model_dump(mode="json"),
        "ranking_application_blocked": True,
    }
    assert_ranking_rollout_payload_safe(payload)
    return payload


def render_candidate_ranking_rollout_markdown(
    evidence: CandidateRankingRolloutGateEvidence,
) -> str:
    export_candidate_ranking_rollout_json(evidence)
    lines = [
        "# P8T Candidate Ranking Rollout Readiness / Promotion Gate",
        "",
        f"- Gate: `{evidence.gate_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Source review: `{evidence.source_canary_review_id}`",
        f"- Source execution: `{evidence.source_execution_id}`",
        f"- P8S status: **{evidence.source_p8s_status.value}**",
        f"- P8R status: **{evidence.source_p8r_status.value}**",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        f"- Approved canary days: `{evidence.approved_canary_day_count}`",
        f"- Breach day ratio: `{evidence.breach_day_ratio}`",
        f"- Replay failures: `{evidence.replay_failure_count}`",
        f"- Worst top-N drift: `{evidence.worst_top_n_drift_ratio}`",
        f"- Worst rank Δ: `{evidence.worst_rank_delta}`",
        f"- Worst daily churn: `{evidence.worst_daily_churn_ratio}`",
        f"- Worst top-N overlap: `{evidence.worst_top_n_overlap_ratio}`",
        "- Ranking application allowed: false",
        "- Ranking / target replacement allowed: false / false",
        "- Order intent / paper order / OMS draft allowed: false",
        "- Rollback execution allowed: false",
        f"- Network calls: `{evidence.network_calls}`",
        "",
        "## Operator approvals",
        "",
        "| Approval | Satisfied | Reviewer |",
        "|---|---|---|",
    ]
    lines.extend(
        f"| {item.approval_type.value} | {str(item.satisfied).lower()} | "
        f"{item.reviewer_name or 'NONE'} |"
        for item in evidence.approval_requirements
    )
    lines.extend(
        [
            "",
            "## Rollback readiness",
            "",
            "| Check | Passed | Severity |",
            "|---|---|---|",
        ]
    )
    lines.extend(
        f"| {item.check_name} | {str(item.passed).lower()} | {item.severity.value} |"
        for item in evidence.rollback_readiness_checks
    )
    lines.extend(
        [
            "",
            "## Final safety gate",
            "",
            "| Check | Passed |",
            "|---|---|",
        ]
    )
    lines.extend(
        f"| {item.check_name} | {str(item.passed).lower()} |"
        for item in evidence.final_safety_gate_checks
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            "RANKING_ROLLOUT_READY_CANDIDATE grants NO authority to apply, "
            "replace, or mutate the production P5C candidate ranking. This is "
            "promotion-gate evidence only; ranking application stays blocked.",
            "",
        ]
    )
    return "\n".join(lines)
