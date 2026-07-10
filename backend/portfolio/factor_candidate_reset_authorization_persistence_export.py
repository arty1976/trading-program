"""P9K secret-safe JSON/Markdown exports for stored RESET authorizations."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    assert_reset_authorization_safe,
)
from backend.portfolio.factor_candidate_reset_authorization_export import (
    export_reset_authorization_json,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    RESET_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION,
    StoredResetAuthorization,
)


class ResetAuthorizationExportError(RuntimeError):
    """Raised when P9K export payloads are unsafe."""


def export_stored_reset_authorization_json(
    stored: StoredResetAuthorization,
) -> dict[str, Any]:
    try:
        assert_reset_authorization_safe(stored.evidence)
    except Exception as exc:
        raise ResetAuthorizationExportError("P9K_EXPORT_UNSAFE") from exc
    payload = export_reset_authorization_json(stored.evidence)
    snapshot = stored.snapshot
    payload["reset_authorization_persistence"] = {
        "schema_version": RESET_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION,
        "source_evidence_schema_version": stored.evidence.schema_version,
        "evidence_status": stored.evidence_status.value,
        "reset_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "order_oms_kis_network_calls": 0,
        "transition_applied": False,
        "reset_applied": False,
        "rollback_executed": False,
        "snapshot": {
            "evidence_action_count": snapshot.evidence_action_count,
            "total_action_count": snapshot.total_action_count,
            "post_evidence_action_count": snapshot.post_evidence_action_count,
            "revoked_after_evidence": snapshot.revoked_after_evidence,
            "revoking_action_id": snapshot.revoking_action_id,
            "revoking_operator_name": snapshot.revoking_operator_name,
            "revoking_action": (
                snapshot.revoking_action.value if snapshot.revoking_action else None
            ),
        },
        "authorization_actions": [
            {
                "sequence_index": action.sequence_index,
                "action_id": action.action_id,
                "previous_action_id": action.previous_action_id,
                "close_apply_id": action.close_apply_id,
                "action": action.operator_action.action.value,
                "operator_name": action.operator_action.operator_name,
                "recorded_at": action.operator_action.recorded_at.isoformat(),
                "post_evidence": index >= snapshot.evidence_action_count,
            }
            for index, action in enumerate(stored.actions)
        ],
        "activation_lineage": [
            {
                "sequence_index": transition.sequence_index,
                "transition_id": transition.transition_id,
                "previous_transition_id": transition.previous_transition_id,
                "action": transition.action.value,
                "from_state": transition.from_state.value,
                "to_state": transition.to_state.value,
                "output_mode": transition.output_mode.value,
            }
            for transition in stored.activation_lineage
        ],
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_reset_authorization_markdown(
    stored: StoredResetAuthorization,
) -> str:
    export_stored_reset_authorization_json(stored)
    evidence = stored.evidence
    snapshot = stored.snapshot
    lines = [
        "# P9K RESET Authorization Persistence Review",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- P9E close / P9D CTAE: `{evidence.close_apply_id}`",
        f"- P9C confirm authorization: `{evidence.confirm_authorization_id}`",
        f"- P9B confirm candidate: `{evidence.confirm_candidate_id}`",
        f"- P9A rollback apply: `{evidence.rollback_apply_id}`",
        f"- P8Z request authorization: `{evidence.request_authorization_id}`",
        f"- P8Y monitoring candidate: `{evidence.monitoring_candidate_id}`",
        f"- Summary: `{evidence.summary_id}`",
        f"- Current P9D head: `{evidence.current_activation_transition_id}`",
        f"- Activation state: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        f"- Proposed RESET: **{evidence.from_state} -> {evidence.to_state}**",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approvals}`",
        f"- Expires at: `{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Reset applied: false",
        "- Transition applied: false",
        "- Rollback executed: false",
        "- Ranking replacement allowed: false",
        "- Order / OMS / KIS / broker path allowed: false",
        "",
        "## Snapshot position",
        "",
        f"- Evidence was cut after `{snapshot.evidence_action_count}` of "
        f"`{snapshot.total_action_count}` journal actions",
        f"- Post-evidence actions: `{snapshot.post_evidence_action_count}`",
        f"- Revoked after evidence: `{str(snapshot.revoked_after_evidence).lower()}`",
    ]
    if snapshot.revoked_after_evidence:
        lines.append(
            f"- Revoked by **{snapshot.revoking_action.value}** from "
            f"`{snapshot.revoking_operator_name}` (`{snapshot.revoking_action_id}`)"
        )
    lines.extend(
        [
            "",
            "## P9H RSAA authorization journal",
            "",
            "| Seq | Action | Operator | Recorded at | Post-evidence |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {action.sequence_index} | {action.operator_action.action.value} | "
        f"{action.operator_action.operator_name} | "
        f"{action.operator_action.recorded_at.isoformat()} | "
        f"{str(index >= snapshot.evidence_action_count).lower()} |"
        for index, action in enumerate(stored.actions)
    )
    lines.extend(
        [
            "",
            "## P8U transition lineage",
            "",
            "| Seq | Transition | Action | From to | Output |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {transition.sequence_index} | `{transition.transition_id}` | "
        f"{transition.action.value} | {transition.from_state.value} to "
        f"{transition.to_state.value} | {transition.output_mode.value} |"
        for transition in stored.activation_lineage
    )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "AUTHORIZATION_ACTIVE means an operator may still run the P8U RESET "
            "action by hand. P9K never applies that transition, never executes a "
            "rollback, never replaces ranking output, and never touches order / "
            "OMS / KIS / broker paths. This report is audit-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
