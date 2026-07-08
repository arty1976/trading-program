"""P9F secret-safe JSON/Markdown exports for stored rollback authorizations."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    assert_request_rollback_authorization_safe,
)
from backend.portfolio.factor_candidate_rollback_authorization_export import (
    export_request_rollback_authorization_json,
)
from backend.portfolio.factor_candidate_rollback_authorization_persistence_models import (
    StoredRollbackAuthorization,
)


class RollbackAuthorizationExportError(RuntimeError):
    """Raised when P9F export payloads are unsafe."""


def export_stored_rollback_authorization_json(
    stored: StoredRollbackAuthorization,
) -> dict[str, Any]:
    try:
        assert_request_rollback_authorization_safe(stored.evidence)
    except Exception as exc:
        raise RollbackAuthorizationExportError("P9F_EXPORT_UNSAFE") from exc
    payload = export_request_rollback_authorization_json(stored.evidence)
    snapshot = stored.snapshot
    payload["rollback_authorization_persistence"] = {
        "evidence_status": stored.evidence_status.value,
        "ranking_replacement_blocked": True,
        "rollback_execution_blocked": True,
        "transition_applied": False,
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
                "sequence_index": a.sequence_index,
                "action_id": a.action_id,
                "previous_action_id": a.previous_action_id,
                "action": a.operator_action.action.value,
                "operator_name": a.operator_action.operator_name,
                "recorded_at": a.operator_action.recorded_at.isoformat(),
                "post_evidence": index >= snapshot.evidence_action_count,
            }
            for index, a in enumerate(stored.actions)
        ],
        "activation_lineage": [
            {
                "sequence_index": t.sequence_index,
                "transition_id": t.transition_id,
                "previous_transition_id": t.previous_transition_id,
                "action": t.action.value,
                "from_state": t.from_state.value,
                "to_state": t.to_state.value,
                "output_mode": t.output_mode.value,
            }
            for t in stored.activation_lineage
        ],
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_rollback_authorization_markdown(
    stored: StoredRollbackAuthorization,
) -> str:
    export_stored_rollback_authorization_json(stored)
    evidence = stored.evidence
    snapshot = stored.snapshot
    lines = [
        "# P9F Rollback Authorization Persistence Review",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Monitoring candidate: `{evidence.candidate_id}` (summary `{evidence.summary_id}`)",
        f"- Activation transition: `{evidence.activation_transition_id}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Source gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Activation state: **{evidence.activation_state.value}** "
        f"({evidence.activation_output_mode.value})",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approval_count}`",
        f"- Expires at: `{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollback execution allowed: false",
        "- Transition applied: false",
        "- Rollback executed: false",
        "- Ranking replacement allowed: false",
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
            f"`{snapshot.revoking_operator_name}` "
            f"(`{snapshot.revoking_action_id}`)"
        )
    lines.extend(
        [
            "",
            "## P8Z authorization journal",
            "",
            "| Seq | Action | Operator | Recorded at | Post-evidence |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {a.sequence_index} | {a.operator_action.action.value} | "
        f"{a.operator_action.operator_name} | "
        f"{a.operator_action.recorded_at.isoformat()} | "
        f"{str(index >= snapshot.evidence_action_count).lower()} |"
        for index, a in enumerate(stored.actions)
    )
    lines.extend(
        [
            "",
            "## P8U transition lineage",
            "",
            "| Seq | Transition | Action | From → To | Output |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {t.sequence_index} | `{t.transition_id}` | {t.action.value} | "
        f"{t.from_state.value} → {t.to_state.value} | {t.output_mode.value} |"
        for t in stored.activation_lineage
    )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "AUTHORIZATION_ACTIVE means an operator may still run the P8U "
            "REQUEST_ROLLBACK action by hand. P9F never applies that transition, "
            "never executes a system rollback, and never replaces the production "
            "P5C candidate ranking. This report is analysis-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
