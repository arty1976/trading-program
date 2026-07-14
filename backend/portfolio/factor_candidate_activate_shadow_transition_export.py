"""P9S secret-safe ACTIVATE_SHADOW apply exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_activate_shadow_transition_contracts import (
    assert_activate_shadow_payload_safe,
    assert_activate_shadow_transition_apply_safe,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
    ShadowActivationTransitionApplyStatus,
)


SINGLE_OPERATOR_NOTICE = (
    "This system is operated by one real decision-maker/operator. The same "
    "principal performed INITIATE, waited out the cooldown, performed CONFIRM, and "
    "then performed this apply. No second operator was requested, generated, "
    "simulated, or inferred."
)

SHADOW_ACTIVE_NOTICE = (
    "SHADOW_ACTIVE / DUAL_WRITE_SHADOW enables non-authoritative shadow output "
    "only. It does not make the adopted ranking authoritative, does not replace "
    "the legacy ranking, does not change candidate selection or target weights, "
    "and does not authorize order submission."
)


def export_activate_shadow_transition_apply_json(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, Any]:
    assert_activate_shadow_transition_apply_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "activate_shadow_transition_apply": evidence.model_dump(mode="json"),
        "governance_mode": evidence.governance_mode.value,
        "one_real_operator": True,
        "two_time_separated_confirmations": True,
        "second_operator_required": False,
        "co_operator_present": False,
        "single_operator_notice": SINGLE_OPERATOR_NOTICE,
        "shadow_active_notice": SHADOW_ACTIVE_NOTICE,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "adopted_ranking_authoritative": False,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
        "capture_execution_started": False,
        "rollback_executed": False,
    }
    assert_activate_shadow_payload_safe(payload)
    return payload


def render_activate_shadow_transition_apply_markdown(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> str:
    export_activate_shadow_transition_apply_json(evidence)
    applied = (
        evidence.status
        is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
    )
    lines = [
        "# P9S ACTIVATE_SHADOW Transition Apply",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Governance mode: **{evidence.governance_mode.value}**",
        f"- Real operators required: `{evidence.required_real_operator_count}`",
        f"- Authorization actions required: "
        f"`{evidence.required_authorization_action_count}`",
        f"- Co-operator required: `{_flag(evidence.co_operator_required)}`",
        "",
        "## Governance",
        "",
        SINGLE_OPERATOR_NOTICE,
        "",
        f"- Designated operator principal: "
        f"`{evidence.designated_operator_principal_id}`",
        f"- Applying operator principal: `{evidence.apply_operator_principal_id}`",
        f"- Applying operator display name: "
        f"`{evidence.apply_operator_display_name or 'NONE'}` (audit metadata only)",
        f"- P9R authorization: `{evidence.authorization_id}`",
        f"- INITIATE action: `{evidence.initiate_action_id or 'NONE'}`",
        f"- CONFIRM action: `{evidence.confirm_action_id or 'NONE'}`",
        f"- Initiated at: `{_stamp(evidence.initiated_at)}`",
        f"- Earliest confirm at: `{_stamp(evidence.earliest_confirm_at)}`",
        f"- Confirmed at: `{_stamp(evidence.confirmed_at)}`",
        f"- Expires at: `{_stamp(evidence.expires_at)}`",
        f"- Cooldown satisfied: `{_flag(evidence.cooldown_satisfied)}`",
        f"- Within TTL at apply: `{_flag(evidence.authorization_within_ttl)}`",
        f"- Same principal verified: `{_flag(evidence.same_principal_verified)}`",
        f"- Governance proof: `{evidence.governance_proof_fingerprint or 'NONE'}`",
        "",
        "## Source verification",
        "",
        f"- Authorization still authorized: "
        f"`{_flag(evidence.authorization_still_authorized)}`",
        f"- Authorization journal replay verified: "
        f"`{_flag(evidence.authorization_journal_replay_verified)}`",
        f"- P9Q readiness verified: `{_flag(evidence.readiness_verified)}`",
        f"- Activation binding verified: "
        f"`{_flag(evidence.activation_binding_verified)}`",
        f"- Source gate verified: `{_flag(evidence.source_gate_verified)}`",
        "",
        "## P8U transition",
        "",
        f"- Pre-apply state: **{evidence.observed_pre_apply_state.value}** "
        f"({evidence.observed_pre_apply_output_mode.value})",
        f"- Pre-apply head: `{evidence.observed_pre_apply_head or 'NONE'}`",
        f"- Source ARM_DRY_RUN CRAT: "
        f"`{evidence.source_arm_dry_run_transition_id or 'NONE'}`",
        f"- Applied ACTIVATE_SHADOW CRAT: "
        f"`{evidence.applied_transition_id or 'NONE'}`",
        f"- Resulting state: "
        f"**{evidence.resulting_activation_state.value if evidence.resulting_activation_state else 'NONE'}**",
        f"- Resulting output mode: "
        f"**{evidence.resulting_output_mode.value if evidence.resulting_output_mode else 'NONE'}**",
        f"- Adoption / gate: `{evidence.adoption_id or 'NONE'}` / "
        f"`{evidence.source_gate_id or 'NONE'}`",
        "",
        "## Safety",
        "",
        SHADOW_ACTIVE_NOTICE,
        "",
        f"- Network calls: `{evidence.network_calls}`",
        "- Second operator required: false",
        "- Co-operator present: false",
        "- Rollout started: false",
        "- Dual-write capture started: false",
        "- Adopted ranking authoritative: false",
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
            (
                "The P8U journal advanced DRY_RUN_ARMED -> SHADOW_ACTIVE. Shadow "
                "dual-write output is now enabled and non-authoritative."
                if applied
                else (
                    "ACTIVATE_SHADOW was NOT applied. The P8U journal is unchanged "
                    "and the rollout remains at its previous state."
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
