"""P9J secret-safe JSON/Markdown exports for stored RESET transition applies."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_reset_transition_contracts import (
    assert_reset_transition_apply_safe,
)
from backend.portfolio.factor_candidate_reset_transition_export import (
    export_reset_transition_apply_json,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    StoredResetTransitionApply,
    reset_transition_carry_through,
)


class ResetTransitionExportError(RuntimeError):
    """Raised when P9J export payloads are unsafe."""


def export_stored_reset_transition_json(
    stored: StoredResetTransitionApply,
) -> dict[str, Any]:
    try:
        assert_reset_transition_apply_safe(stored.evidence)
    except Exception as exc:
        raise ResetTransitionExportError("P9J_EXPORT_UNSAFE") from exc
    payload = export_reset_transition_apply_json(stored.evidence)
    payload["reset_transition_persistence"] = {
        "evidence_status": stored.evidence_status.value,
        "reset_chain": reset_transition_carry_through(stored.evidence),
        "ranking_replacement_blocked": True,
        "rollback_execution_blocked": True,
        "rollback_executed": False,
        "order_oms_kis_calls": 0,
        "transition_lineage": [
            {
                "sequence_index": t.sequence_index,
                "transition_id": t.transition_id,
                "previous_transition_id": t.previous_transition_id,
                "action": t.action.value,
                "from_state": t.from_state.value,
                "to_state": t.to_state.value,
                "output_mode": t.output_mode.value,
            }
            for t in stored.transition_lineage
        ],
        "authorization_lineage": [
            {
                "sequence_index": a.sequence_index,
                "action_id": a.action_id,
                "previous_action_id": a.previous_action_id,
                "action": a.operator_action.action.value,
                "operator_name": a.operator_action.operator_name,
                "recorded_at": a.operator_action.recorded_at.isoformat(),
            }
            for a in stored.authorization_lineage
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
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_reset_transition_markdown(
    stored: StoredResetTransitionApply,
) -> str:
    export_stored_reset_transition_json(stored)
    evidence = stored.evidence
    chain = reset_transition_carry_through(evidence)
    lines = [
        "# P9J RESET Transition Persistence Review",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Reset applied: `{str(evidence.reset_applied).lower()}`",
        f"- Transition applied: `{str(evidence.transition_applied).lower()}`",
        f"- Resulting state: **{evidence.resulting_activation_state.value if evidence.resulting_activation_state else 'UNCHANGED'}**"
        + (
            f" ({evidence.resulting_output_mode.value})"
            if evidence.resulting_output_mode
            else ""
        ),
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollback executed: false",
        "- Rollback execution allowed: false",
        "- Ranking replacement allowed: false",
        "- Order / OMS / KIS path touched: no",
        "",
        "## Reset chain carry-through",
        "",
        "| Phase | Id |",
        "|---|---|",
        f"| P9H reset authorization | `{chain['authorization_id']}` |",
        f"| P9E close apply | `{chain['close_apply_id']}` |",
        f"| P9C confirm authorization | `{chain['confirm_authorization_id']}` |",
        f"| P9B confirm candidate | `{chain['confirm_candidate_id']}` |",
        f"| P9A rollback apply | `{chain['rollback_apply_id']}` |",
        f"| P8Z request authorization | `{chain['request_authorization_id']}` |",
        f"| P8Y monitoring candidate | `{chain['monitoring_candidate_id']}` |",
        f"| P8X monitoring summary | `{chain['summary_id']}` |",
        "",
        "## P8U transition lineage",
        "",
        "| Seq | Transition | Action | From -> To | Output |",
        "|---:|---|---|---|---|",
    ]
    lines.extend(
        f"| {t.sequence_index} | `{t.transition_id}` | {t.action.value} | "
        f"{t.from_state.value} -> {t.to_state.value} | {t.output_mode.value} |"
        for t in stored.transition_lineage
    )
    lines.extend(
        [
            "",
            "## P9H authorization lineage",
            "",
            "| Seq | Action | Operator | Recorded at |",
            "|---:|---|---|---|",
        ]
    )
    lines.extend(
        f"| {a.sequence_index} | {a.operator_action.action.value} | "
        f"{a.operator_action.operator_name} | "
        f"{a.operator_action.recorded_at.isoformat()} |"
        for a in stored.authorization_lineage
    )
    lines.extend(["", "## Post-reset reviews", ""])
    if stored.reviews:
        for review in stored.reviews:
            lines.append(
                f"- `{review.review_id}`: **{review.decision.value}** "
                f"by {review.operator_name} - {review.reason}"
            )
    else:
        lines.append("- No reviews yet")
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "RESET_CYCLE_CLOSED means the P8U journal reads DISABLED / NONE and "
            "the closed rollback cycle can be audited from stored RSTE, CRAT, "
            "RSAA, and CTAE lineage. P9J never executes a rollback, never "
            "replaces ranking output, and never touches order / OMS / KIS.",
            "",
        ]
    )
    return "\n".join(lines)
