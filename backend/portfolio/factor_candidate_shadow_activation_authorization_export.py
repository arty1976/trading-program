"""P9R secret-safe authorization action / evidence exports.

Exports carry identifiers, fingerprints, statuses, and timestamps only. They never
carry account numbers, tokens, credentials, raw broker payloads, KIS headers, hash
keys, TR IDs, broker order IDs, or unrestricted raw source JSON.
"""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_activation_authorization_contracts import (
    assert_shadow_activation_authorization_action_safe,
    assert_shadow_activation_authorization_payload_safe,
    assert_shadow_activation_authorization_safe,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION,
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationEvidence,
    ShadowActivationAuthorizationStatus,
)


SINGLE_OPERATOR_NOTICE = (
    "This authorization was produced by one real operator through two separate, "
    "time-separated confirmations. It is not a two-person approval. It does not "
    "apply ACTIVATE_SHADOW."
)


def export_shadow_activation_authorization_action_json(
    action: ShadowActivationAuthorizationAction,
) -> dict[str, Any]:
    assert_shadow_activation_authorization_action_safe(action)
    payload = {
        "schema_version": action.schema_version,
        "shadow_activation_authorization_action": action.model_dump(mode="json"),
        "governance_mode": action.governance_policy.governance_mode.value,
        "single_operator_two_step": True,
        "two_person_approval": False,
        "activate_shadow_apply_blocked": True,
        "shadow_dual_write_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "transition_applied": False,
        "activate_shadow_applied": False,
        "shadow_activated": False,
    }
    assert_shadow_activation_authorization_payload_safe(payload)
    return payload


def export_shadow_activation_authorization_json(
    evidence: ShadowActivationAuthorizationEvidence,
) -> dict[str, Any]:
    assert_shadow_activation_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "shadow_activation_authorization": evidence.model_dump(mode="json"),
        "governance_mode": evidence.governance_mode.value,
        "single_operator_two_step": True,
        "two_person_approval": False,
        "single_operator_notice": SINGLE_OPERATOR_NOTICE,
        "activate_shadow_apply_blocked": True,
        "shadow_dual_write_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "activate_shadow_applied": False,
        "shadow_activated": False,
        "dual_write_started": False,
        "rollback_executed": False,
    }
    assert_shadow_activation_authorization_payload_safe(payload)
    return payload


def export_shadow_activation_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION,
        "shadow_activation_authorization_state": state.model_dump(mode="json"),
        "single_operator_two_step": True,
        "two_person_approval": False,
        "activate_shadow_apply_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "transition_applied": False,
        "activate_shadow_applied": False,
        "shadow_activated": False,
    }
    assert_shadow_activation_authorization_payload_safe(payload)
    return payload


def render_shadow_activation_authorization_markdown(
    evidence: ShadowActivationAuthorizationEvidence,
) -> str:
    export_shadow_activation_authorization_json(evidence)
    authorized = (
        evidence.status
        is ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
    )
    lines = [
        "# P9R Shadow Activation Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Governance mode: **{evidence.governance_mode.value}**",
        f"- Designated operator principal: "
        f"`{evidence.designated_operator_principal_id}`",
        f"- Required operators: `{evidence.required_operator_count}`",
        f"- Confirmations: `{evidence.completed_confirmation_count}/"
        f"{evidence.required_confirmation_count}`",
        "",
        "## Two-step timeline",
        "",
        f"- Initiated by: `{evidence.initiated_by_principal_id or 'NONE'}`",
        f"- Initiated at: `{_stamp(evidence.initiated_at)}`",
        f"- Earliest confirm at: `{_stamp(evidence.earliest_confirm_at)}`",
        f"- Confirmed by: `{evidence.confirmed_by_principal_id or 'NONE'}`",
        f"- Confirmed at: `{_stamp(evidence.confirmed_at)}`",
        f"- Expires at: `{_stamp(evidence.expires_at)}`",
        f"- Cooldown satisfied: `{_flag(evidence.cooldown_satisfied)}`",
        f"- Within TTL: `{_flag(evidence.authorization_within_ttl)}`",
        f"- Same principal verified: `{_flag(evidence.same_principal_verified)}`",
        f"- Rejected by: `{evidence.rejected_by_principal_id or 'NONE'}`",
        f"- Withdrawn by: `{evidence.withdrawn_by_principal_id or 'NONE'}`",
        "",
        "## Source status",
        "",
        f"- P9Q readiness status: **{evidence.readiness_status}**",
        f"- Readiness verified: `{_flag(evidence.readiness_verified)}`",
        f"- Activation binding verified: "
        f"`{_flag(evidence.activation_binding_verified)}`",
        f"- Source gate verified: `{_flag(evidence.source_gate_verified)}`",
        f"- Lineage verified: `{_flag(evidence.lineage_verified)}`",
        "",
        "## Live P8U activation head",
        "",
        f"- Observed state: **{evidence.observed_activation_state.value}**",
        f"- Observed output mode: **{evidence.observed_output_mode.value}**",
        f"- Observed head: `{evidence.observed_activation_head or 'NONE'}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- P8T source gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        "",
        "## Proposed future transition",
        "",
        f"- Proposed action: **{evidence.proposed_action.value}**",
        f"- States: **{evidence.proposed_from_state.value} -> "
        f"{evidence.proposed_to_state.value}**",
        f"- Output mode: **{evidence.proposed_output_mode.value}**",
        "",
        "## Source lineage",
        "",
        "| Phase | Id |",
        "|---|---|",
        f"| P9Q readiness / SARE | `{evidence.readiness_id}` |",
        f"| P9O/P9N ARM_DRY_RUN apply / ADTE | `{evidence.arm_dry_run_apply_id}` |",
        f"| P9P/P9M start authorization / NSAE | "
        f"`{evidence.new_rollout_start_authorization_id}` |",
        f"| P9L new rollout readiness / NRRE | "
        f"`{evidence.new_rollout_readiness_id}` |",
        f"| P9N ARM_DRY_RUN CRAT | "
        f"`{evidence.arm_dry_run_transition_id or 'NONE'}` |",
        f"| P9I RESET CRAT | `{evidence.reset_transition_id}` |",
        f"| P9D CONFIRM_ROLLBACK CRAT | `{evidence.confirm_transition_id}` |",
        "",
        "## Safety",
        "",
        f"- Network calls: `{evidence.network_calls}`",
        "- Transition applied: false",
        "- ARM_DRY_RUN applied: false",
        "- ACTIVATE_SHADOW applied: false",
        "- Shadow activated: false",
        "- Dual-write started: false",
        "- Rollout started: false",
        "- Ranking / candidate / target-weight replacement allowed: false",
        "- Order / OMS / KIS / broker path allowed: false",
        "- Rollback executed: false",
        "",
        "## Reason codes",
        "",
    ]
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing / mismatched inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            "## Governance",
            "",
            SINGLE_OPERATOR_NOTICE,
            "",
            (
                "SHADOW_ACTIVATION_AUTHORIZED means only that a future P9S may attempt "
                "ACTIVATE_SHADOW after another complete fresh validation. P8U was not "
                "modified, shadow is not active, dual-write did not start, adopted "
                "ranking did not become authoritative, and no order path was opened."
                if authorized
                else (
                    "This readiness candidate is NOT authorized for shadow activation. "
                    "No operator may run ACTIVATE_SHADOW on the strength of this "
                    "evidence."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _stamp(value: Any) -> str:
    return value.isoformat() if value is not None else "NONE"


def _flag(value: bool) -> str:
    return str(value).lower()
