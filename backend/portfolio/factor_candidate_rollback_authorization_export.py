"""P8Z secret-safe authorization action / evidence exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    assert_request_rollback_authorization_safe,
    assert_rollback_authorization_action_safe,
    assert_rollback_authorization_payload_safe,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationStatus,
)


def export_rollback_authorization_action_json(
    evidence: RollbackAuthorizationActionEvidence,
) -> dict[str, Any]:
    assert_rollback_authorization_action_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "rollback_authorization_action": evidence.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
    }
    assert_rollback_authorization_payload_safe(payload)
    return payload


def export_request_rollback_authorization_json(
    evidence: RequestRollbackAuthorizationEvidence,
) -> dict[str, Any]:
    assert_request_rollback_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "request_rollback_authorization": evidence.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "transition_applied": False,
        "rollback_executed": False,
    }
    assert_rollback_authorization_payload_safe(payload)
    return payload


def export_rollback_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": "p8z.v1",
        "rollback_authorization_state": state.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
    }
    assert_rollback_authorization_payload_safe(payload)
    return payload


def render_request_rollback_authorization_markdown(
    evidence: RequestRollbackAuthorizationEvidence,
) -> str:
    export_request_rollback_authorization_json(evidence)
    authorized = (
        evidence.status is RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED
    )
    lines = [
        "# P8Z REQUEST_ROLLBACK Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Candidate: `{evidence.candidate_id}` (summary `{evidence.summary_id}`)",
        f"- Activation transition: `{evidence.activation_transition_id}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Source gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Activation state: **{evidence.activation_state.value}** "
        f"({evidence.activation_output_mode.value})",
        f"- Binding verified: `{str(evidence.activation_binding_verified).lower()}`",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approval_count}`",
        f"- First approved at: `{evidence.first_approved_at.isoformat() if evidence.first_approved_at else 'NONE'}`",
        f"- Expires at: `{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
        f"- Rejected by: `{evidence.rejected_by or 'NONE'}`",
        f"- Withdrawn by: `{evidence.withdrawn_by or 'NONE'}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollback execution allowed: false",
        "- Transition applied: false",
        "- Rollback executed: false",
        "- Ranking replacement allowed: false",
        "",
        "## Approvers",
        "",
    ]
    if evidence.approver_names:
        lines.extend(f"- {name}" for name in evidence.approver_names)
    else:
        lines.append("- No approvals yet")
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing / mismatched inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            (
                "REQUEST_ROLLBACK_AUTHORIZED means an operator MAY NOW MANUALLY run "
                f"the P8U {evidence.authorized_action} action "
                f"({evidence.authorized_from_state} -> {evidence.authorized_to_state}). "
                "P8Z does not apply that transition, does not execute a rollback, and "
                "never replaces the production P5C candidate ranking."
                if authorized
                else (
                    "This candidate is NOT authorized. No operator may run the P8U "
                    "REQUEST_ROLLBACK action on the strength of this evidence. P8Z "
                    "never applies a transition or replaces the P5C ranking."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
