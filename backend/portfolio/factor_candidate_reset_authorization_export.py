"""P9H secret-safe authorization action / evidence exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    assert_reset_authorization_action_safe,
    assert_reset_authorization_payload_safe,
    assert_reset_authorization_safe,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationStatus,
)


def export_reset_authorization_action_json(
    evidence: ResetAuthorizationActionEvidence,
) -> dict[str, Any]:
    assert_reset_authorization_action_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "reset_authorization_action": evidence.model_dump(mode="json"),
        "reset_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
        "reset_applied": False,
        "rollback_executed": False,
    }
    assert_reset_authorization_payload_safe(payload)
    return payload


def export_reset_authorization_json(
    evidence: ResetAuthorizationEvidence,
) -> dict[str, Any]:
    assert_reset_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "reset_authorization": evidence.model_dump(mode="json"),
        "reset_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "transition_applied": False,
        "reset_applied": False,
        "rollback_executed": False,
    }
    assert_reset_authorization_payload_safe(payload)
    return payload


def export_reset_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": "p9h.v1",
        "reset_authorization_state": state.model_dump(mode="json"),
        "reset_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "transition_applied": False,
        "reset_applied": False,
        "rollback_executed": False,
    }
    assert_reset_authorization_payload_safe(payload)
    return payload


def render_reset_authorization_markdown(
    evidence: ResetAuthorizationEvidence,
) -> str:
    export_reset_authorization_json(evidence)
    authorized = evidence.status is ResetAuthorizationStatus.RESET_AUTHORIZED
    lines = [
        "# P9H RESET Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Chain close verified: `{str(evidence.chain_close_verified).lower()}`",
        f"- Activation binding verified: "
        f"`{str(evidence.activation_binding_verified).lower()}`",
        "",
        "## Rollback chain carry-through",
        "",
        "| Phase | Id |",
        "|---|---|",
        f"| P9E close / P9D CTAE | `{evidence.close_apply_id}` |",
        f"| P9C confirm authorization | `{evidence.confirm_authorization_id}` |",
        f"| P9B confirm candidate | `{evidence.confirm_candidate_id}` |",
        f"| P9A rollback apply | `{evidence.rollback_apply_id}` |",
        f"| P8Z request authorization | `{evidence.request_authorization_id}` |",
        f"| P8Y monitoring candidate | `{evidence.monitoring_candidate_id}` |",
        f"| P8X monitoring summary | `{evidence.summary_id}` |",
        "",
        "## P8U RESET transition (proposed, not applied)",
        "",
        f"- Proposed action: **{evidence.proposed_action}**",
        f"- States: **{evidence.from_state} -> {evidence.to_state}**",
        f"- Observed state: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        f"- Source transition (P9A CONFIRM source): `{evidence.source_activation_transition_id}`",
        f"- Current head transition (P9D CONFIRM_ROLLBACK): "
        f"`{evidence.current_activation_transition_id}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Source gate: `{evidence.source_gate_id or 'NONE'}`",
        "",
        "## Approvals",
        "",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approvals}`",
        f"- First approved at: `{evidence.first_approved_at.isoformat() if evidence.first_approved_at else 'NONE'}`",
        f"- Expires at: `{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
        f"- Rejected by: `{evidence.rejected_by or 'NONE'}`",
        f"- Withdrawn by: `{evidence.withdrawn_by or 'NONE'}`",
    ]
    if evidence.approver_ids:
        lines.extend(f"- Approver: {name}" for name in evidence.approver_ids)
    lines.extend(
        [
            "",
            "## Safety",
            "",
            f"- Network calls: `{evidence.network_calls}`",
            "- Reset applied: false",
            "- Transition applied: false",
            "- Rollback executed: false",
            "- Reset execution allowed: false",
            "- Ranking replacement allowed: false",
            "- Order / OMS / KIS / broker path allowed: false",
            "",
            "## Reason codes",
            "",
        ]
    )
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing / mismatched inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            (
                "RESET_AUTHORIZED means an operator MAY NOW MANUALLY run the P8U "
                f"{evidence.proposed_action} action "
                f"({evidence.from_state} -> {evidence.to_state}) to prepare a new "
                "factor-ranking rollout. P9H does not apply that transition, does not "
                "append to the P8U journal, does not execute a rollback, and never "
                "replaces the production P5C candidate ranking."
                if authorized
                else (
                    "This closed chain is NOT authorized for RESET. No operator may "
                    "run the P8U RESET action on the strength of this evidence. P9H "
                    "never applies a transition or executes a rollback."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
