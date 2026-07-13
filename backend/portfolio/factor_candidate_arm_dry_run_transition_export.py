"""P9N secret-safe ARM_DRY_RUN transition-apply exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_arm_dry_run_transition_contracts import (
    assert_arm_dry_run_transition_apply_safe,
    assert_arm_dry_run_transition_payload_safe,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
)


def export_arm_dry_run_transition_apply_json(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> dict[str, Any]:
    assert_arm_dry_run_transition_apply_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "arm_dry_run_transition_apply": evidence.model_dump(mode="json"),
        "arm_dry_run_applied": evidence.arm_dry_run_applied,
        "dry_run_armed": evidence.dry_run_armed,
        "shadow_activated": False,
        "rollout_started": False,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_broker_calls": 0,
    }
    assert_arm_dry_run_transition_payload_safe(payload)
    return payload


def render_arm_dry_run_transition_apply_markdown(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> str:
    export_arm_dry_run_transition_apply_json(evidence)
    applied = evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED
    lines = [
        "# P9N ARM_DRY_RUN Transition Apply",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Readiness: `{evidence.readiness_id}`",
        f"- Reset apply: `{evidence.reset_apply_id}`",
        f"- Reset authorization: `{evidence.reset_authorization_id}`",
        f"- Rollback close: `{evidence.rollback_close_id}`",
        f"- Confirm authorization: `{evidence.confirm_authorization_id}`",
        f"- Confirm candidate: `{evidence.confirm_candidate_id}`",
        f"- Rollback apply: `{evidence.rollback_apply_id}`",
        f"- Request authorization: `{evidence.request_authorization_id}`",
        f"- Monitoring candidate: `{evidence.monitoring_candidate_id}` "
        f"(summary `{evidence.summary_id}`)",
        f"- Source RESET transition: `{evidence.source_reset_transition_id}`",
        f"- Source CONFIRM transition: `{evidence.source_confirm_transition_id}`",
        f"- Observed pre-apply head: `{evidence.observed_pre_apply_head or 'NONE'}`",
        f"- Applied transition: `{evidence.applied_transition_id or 'NONE'}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Source gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Applier: `{evidence.applier_operator_name}`",
        f"- Approvers: {', '.join(evidence.approver_ids)}",
        f"- Observed state: **{evidence.observed_pre_apply_state.value}** "
        f"({evidence.observed_pre_apply_output_mode.value})",
        f"- Resulting state: **{evidence.resulting_activation_state.value if evidence.resulting_activation_state else 'UNCHANGED'}**"
        + (
            f" ({evidence.resulting_output_mode.value})"
            if evidence.resulting_output_mode
            else ""
        ),
        f"- Authorization replay verified: "
        f"`{str(evidence.authorization_journal_replay_verified).lower()}`",
        f"- Still authorized: `{str(evidence.authorization_still_authorized).lower()}`",
        f"- Within TTL: `{str(evidence.authorization_within_ttl).lower()}`",
        f"- P9L readiness verified: `{str(evidence.readiness_verified).lower()}`",
        f"- P8U binding verified: "
        f"`{str(evidence.activation_binding_verified).lower()}`",
        f"- Source gate verified: `{str(evidence.source_gate_verified).lower()}`",
        f"- Transition applied: `{str(evidence.transition_applied).lower()}`",
        f"- ARM_DRY_RUN applied: `{str(evidence.arm_dry_run_applied).lower()}`",
        f"- DRY_RUN_ARMED: `{str(evidence.dry_run_armed).lower()}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollout started: false",
        "- Shadow activated: false",
        "- Ranking application / replacement allowed: false / false",
        "- Candidate / target-weight replacement allowed: false / false",
        "- Order / OMS / KIS / broker path touched: no",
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
                "The P8U activation journal advanced DISABLED -> DRY_RUN_ARMED "
                "via the P8U machine. This is dry-run arming only: shadow "
                "activation, adopted-ranking authority, ranking replacement, "
                "target-weight replacement, rollout start, and order paths remain "
                "blocked."
                if applied
                else (
                    "The ARM_DRY_RUN transition was NOT applied. The P8U journal "
                    "is unchanged by P9N, and rollout/shadow/ranking/order paths "
                    "remain blocked."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
