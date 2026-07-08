"""P9C secret-safe authorization action / evidence exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_authorization_action_safe,
    assert_confirm_authorization_payload_safe,
    assert_confirm_rollback_authorization_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationStatus,
    ConfirmRollbackAuthorizationEvidence,
)


def export_confirm_authorization_action_json(
    evidence: ConfirmAuthorizationActionEvidence,
) -> dict[str, Any]:
    assert_confirm_authorization_action_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "confirm_authorization_action": evidence.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
        "rollback_executed": False,
    }
    assert_confirm_authorization_payload_safe(payload)
    return payload


def export_confirm_rollback_authorization_json(
    evidence: ConfirmRollbackAuthorizationEvidence,
) -> dict[str, Any]:
    assert_confirm_rollback_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "confirm_rollback_authorization": evidence.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "transition_applied": False,
        "rollback_executed": False,
    }
    assert_confirm_authorization_payload_safe(payload)
    return payload


def export_confirm_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": "p9c.v1",
        "confirm_authorization_state": state.model_dump(mode="json"),
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
        "rollback_executed": False,
    }
    assert_confirm_authorization_payload_safe(payload)
    return payload


def render_confirm_rollback_authorization_markdown(
    evidence: ConfirmRollbackAuthorizationEvidence,
) -> str:
    export_confirm_rollback_authorization_json(evidence)
    authorized = (
        evidence.status is ConfirmAuthorizationStatus.CONFIRM_ROLLBACK_AUTHORIZED
    )
    lines = [
        "# P9C CONFIRM_ROLLBACK Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Confirm candidate: `{evidence.confirm_candidate_id}`",
        f"- Apply: `{evidence.apply_id}`",
        f"- Request authorization: `{evidence.request_authorization_id}`",
        f"- Monitoring candidate: `{evidence.monitoring_candidate_id}` "
        f"(summary `{evidence.summary_id}`)",
        f"- Source transition: `{evidence.source_transition_id}`",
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
                "CONFIRM_ROLLBACK_AUTHORIZED means an operator MAY NOW MANUALLY run "
                f"the P8U {evidence.authorized_action} action "
                f"({evidence.authorized_from_state} -> {evidence.authorized_to_state}). "
                "P9C does not apply that transition, does not execute a system "
                "rollback, and never replaces the production P5C candidate ranking."
                if authorized
                else (
                    "This candidate is NOT authorized. No operator may run the P8U "
                    "CONFIRM_ROLLBACK action on the strength of this evidence. P9C "
                    "never applies a transition or executes a rollback."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
