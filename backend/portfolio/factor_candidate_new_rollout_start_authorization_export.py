"""P9M secret-safe authorization action / evidence exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_action_safe,
    assert_new_rollout_start_authorization_payload_safe,
    assert_new_rollout_start_authorization_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationStatus,
)


def export_new_rollout_start_authorization_action_json(
    evidence: NewRolloutStartAuthorizationActionEvidence,
) -> dict[str, Any]:
    assert_new_rollout_start_authorization_action_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "new_rollout_start_authorization_action": evidence.model_dump(mode="json"),
        "rollout_start_blocked": True,
        "arm_dry_run_apply_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
    }
    assert_new_rollout_start_authorization_payload_safe(payload)
    return payload


def export_new_rollout_start_authorization_json(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> dict[str, Any]:
    assert_new_rollout_start_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "new_rollout_start_authorization": evidence.model_dump(mode="json"),
        "rollout_start_blocked": True,
        "arm_dry_run_apply_blocked": True,
        "shadow_activation_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
        "shadow_activated": False,
        "rollback_executed": False,
    }
    assert_new_rollout_start_authorization_payload_safe(payload)
    return payload


def export_new_rollout_start_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION,
        "new_rollout_start_authorization_state": state.model_dump(mode="json"),
        "rollout_start_blocked": True,
        "arm_dry_run_apply_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
    }
    assert_new_rollout_start_authorization_payload_safe(payload)
    return payload


def render_new_rollout_start_authorization_markdown(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> str:
    export_new_rollout_start_authorization_json(evidence)
    authorized = (
        evidence.status
        is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    )
    lines = [
        "# P9M New Rollout Start Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Readiness verified: `{str(evidence.readiness_verified).lower()}`",
        f"- Activation binding verified: "
        f"`{str(evidence.activation_binding_verified).lower()}`",
        f"- Lineage verified: `{str(evidence.lineage_verified).lower()}`",
        "",
        "## Source lineage",
        "",
        "| Phase | Id |",
        "|---|---|",
        f"| P9L readiness / NRRE | `{evidence.readiness_id}` |",
        f"| P9J RESET close / RSTE | `{evidence.reset_apply_id}` |",
        f"| P9K RESET authorization / RSAE | `{evidence.reset_authorization_id}` |",
        f"| P9E rollback close / CTAE | `{evidence.rollback_close_id}` |",
        f"| P9C confirm authorization / CFAE | `{evidence.confirm_authorization_id}` |",
        f"| P9B confirm candidate / CRCC | `{evidence.confirm_candidate_id}` |",
        f"| P9A rollback apply / RTAE | `{evidence.rollback_apply_id}` |",
        f"| P8Z request authorization / RRAE | `{evidence.request_authorization_id}` |",
        f"| P8Y monitoring candidate / DMRC | `{evidence.monitoring_candidate_id}` |",
        f"| P8X monitoring summary / CDMS | `{evidence.summary_id}` |",
        f"| P9D CONFIRM_ROLLBACK CRAT | `{evidence.confirm_transition_id}` |",
        f"| P9I RESET CRAT | `{evidence.reset_transition_id}` |",
        "",
        "## Proposed future transition",
        "",
        f"- Proposed action: **{evidence.proposed_action}**",
        f"- States: **{evidence.proposed_from_state} -> "
        f"{evidence.proposed_to_state}**",
        f"- Observed P8U head: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        f"- Adoption / gate: `{evidence.adoption_id}` / "
        f"`{evidence.source_gate_id or 'NONE'}`",
        "",
        "## Approvals",
        "",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approvals}`",
        f"- First approved at: "
        f"`{evidence.first_approved_at.isoformat() if evidence.first_approved_at else 'NONE'}`",
        f"- Expires at: "
        f"`{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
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
            "- Rollout started: false",
            "- Transition applied: false",
            "- ARM_DRY_RUN applied: false",
            "- Dry run armed: false",
            "- Shadow activated: false",
            "- Ranking / candidate replacement allowed: false",
            "- Order / OMS / KIS / broker path allowed: false",
            "- Rollback executed: false",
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
                "NEW_ROLLOUT_START_AUTHORIZED means a later P9N/P8U apply path may "
                "run ARM_DRY_RUN after its own checks. P9M does not apply that "
                "transition, does not append to the P8U journal, does not start a "
                "rollout, and never replaces ranking or touches OMS / KIS / broker "
                "paths."
                if authorized
                else (
                    "This readiness candidate is NOT authorized for new rollout "
                    "start. No operator may run ARM_DRY_RUN on the strength of this "
                    "evidence."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
