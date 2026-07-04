"""P8R secret-safe canary execution JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_canary_contracts import assert_candidate_scoring_canary_payload_safe
from backend.portfolio.factor_candidate_canary_execution_contracts import assert_candidate_canary_execution_safe
from backend.portfolio.factor_candidate_canary_execution_models import CandidateScoringCanaryExecutionEvidence


def export_candidate_canary_execution_json(evidence: CandidateScoringCanaryExecutionEvidence) -> dict[str, Any]:
    assert_candidate_canary_execution_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "candidate_scoring_canary_execution": evidence.model_dump(mode="json"),
    }
    assert_candidate_scoring_canary_payload_safe(payload)
    return payload


def render_candidate_canary_execution_markdown(evidence: CandidateScoringCanaryExecutionEvidence) -> str:
    export_candidate_canary_execution_json(evidence)
    lines = [
        "# P8R Read-Only Candidate Scoring Canary Execution Evidence",
        "",
        f"- Execution: `{evidence.execution_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Source plan: `{evidence.source_plan_id}`",
        f"- Window: `{evidence.start_date}` to `{evidence.end_date}`",
        f"- Observation / breach days: `{evidence.observation_day_count}` / `{evidence.breach_day_count}`",
        f"- Replay parity failures: `{evidence.replay_parity_failure_count}`",
        "- Ranking / target replacement allowed: false / false",
        "- Order intent / paper order / OMS draft allowed: false",
        "- Network calls: 0",
        "",
        "## Daily observations",
        "",
        "| Date | Overlap | Max rank Δ | Churn | Replay | Breach |",
        "|---|---:|---:|---:|---|---|",
    ]
    lines.extend(
        f"| {item.as_of_date} | {item.top_n_overlap_ratio} | {item.max_rank_delta} | "
        f"{item.daily_churn_ratio} | {str(item.replay_parity_passed).lower()} | "
        f"{str(item.breach_detected).lower()} |"
        for item in evidence.daily_observations
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    lines.extend(["", "Read-only evidence only; no ranking, target, order, OMS, or KIS path is enabled.", ""])
    return "\n".join(lines)
