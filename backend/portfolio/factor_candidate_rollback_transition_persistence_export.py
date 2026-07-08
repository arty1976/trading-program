"""P9B secret-safe JSON/Markdown exports for stored rollback transition applies."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    assert_rollback_transition_apply_safe,
)
from backend.portfolio.factor_candidate_rollback_transition_export import (
    export_rollback_transition_apply_json,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    RollbackTransitionPreflightEvidence,
    StoredRollbackTransitionApply,
)


class RollbackTransitionExportError(RuntimeError):
    """Raised when P9B export payloads are unsafe."""


def export_stored_rollback_transition_json(
    stored: StoredRollbackTransitionApply,
) -> dict[str, Any]:
    try:
        assert_rollback_transition_apply_safe(stored.evidence)
    except Exception as exc:
        raise RollbackTransitionExportError("P9B_EXPORT_UNSAFE") from exc
    payload = export_rollback_transition_apply_json(stored.evidence)
    payload["rollback_transition_persistence"] = {
        "apply_mode": stored.apply_mode.value,
        "evidence_status": stored.evidence_status.value,
        "ranking_replacement_blocked": True,
        "rollback_execution_blocked": True,
        "rollback_executed": False,
        "lineage": [
            {
                "sequence_index": t.sequence_index,
                "transition_id": t.transition_id,
                "previous_transition_id": t.previous_transition_id,
                "action": t.action.value,
                "from_state": t.from_state.value,
                "to_state": t.to_state.value,
                "output_mode": t.output_mode.value,
            }
            for t in stored.lineage
        ],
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
        "confirm_rollback_candidates": [
            {
                "confirm_candidate_id": c.confirm_candidate_id,
                "source_transition_id": c.source_transition_id,
                "confirm_review_id": c.confirm_review_id,
                "operator_name": c.operator_name,
                "proposed_action": c.proposed_action,
                "from_state": c.from_state,
                "to_state": c.to_state,
                "rollback_execution_allowed": c.rollback_execution_allowed,
                "transition_applied": c.transition_applied,
                "executed": c.executed,
                "generated_at": c.generated_at.isoformat(),
            }
            for c in stored.confirm_candidates
        ],
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def export_stored_preflight_json(
    evidence: RollbackTransitionPreflightEvidence,
) -> dict[str, Any]:
    return {
        "schema_version": evidence.schema_version,
        "rollback_transition_preflight": evidence.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
        "rollback_executed": False,
    }


def render_stored_rollback_transition_markdown(
    stored: StoredRollbackTransitionApply,
) -> str:
    export_stored_rollback_transition_json(stored)
    evidence = stored.evidence
    lines = [
        "# P9B Rollback Transition Persistence Review",
        "",
        f"- Apply: `{evidence.apply_id}` ({stored.apply_mode.value})",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Monitoring candidate: `{evidence.candidate_id}`",
        f"- Source transition: `{evidence.source_transition_id}`",
        f"- Applied transition: `{evidence.applied_transition_id or 'NONE'}`",
        f"- Transition applied: `{str(evidence.transition_applied).lower()}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollback executed: false",
        "- Rollback execution allowed: false",
        "- Ranking replacement allowed: false",
        "",
        "## P8U transition lineage",
        "",
        "| Seq | Transition | Action | From → To | Output |",
        "|---:|---|---|---|---|",
    ]
    lines.extend(
        f"| {t.sequence_index} | `{t.transition_id}` | {t.action.value} | "
        f"{t.from_state.value} → {t.to_state.value} | {t.output_mode.value} |"
        for t in stored.lineage
    )
    lines.extend(["", "## Post-apply reviews", ""])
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
            "## P8U CONFIRM_ROLLBACK candidates",
            "",
            "| Candidate | Action | From → To | Operator |",
            "|---|---|---|---|",
        ]
    )
    if stored.confirm_candidates:
        lines.extend(
            f"| `{c.confirm_candidate_id}` | {c.proposed_action} | "
            f"{c.from_state} → {c.to_state} | {c.operator_name} |"
            for c in stored.confirm_candidates
        )
    else:
        lines.append("| — | — | — | No candidates |")
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "A CONFIRM_ROLLBACK_CANDIDATE only PROPOSES that an operator run the "
            "P8U CONFIRM_ROLLBACK action. P9B never applies a transition, never "
            "executes a system rollback, and never replaces the production P5C "
            "candidate ranking. This report is analysis-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
