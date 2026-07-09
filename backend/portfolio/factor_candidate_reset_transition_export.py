"""P9I secret-safe RESET transition-apply exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_reset_transition_contracts import (
    assert_reset_transition_apply_safe,
    assert_reset_transition_payload_safe,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
    ResetTransitionApplyStatus,
)


def export_reset_transition_apply_json(
    evidence: ResetTransitionApplyEvidence,
) -> dict[str, Any]:
    assert_reset_transition_apply_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "reset_transition_apply": evidence.model_dump(mode="json"),
        # The P8U journal may have advanced; nothing else did.
        "rollback_executed": False,
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "order_oms_kis_calls": 0,
    }
    assert_reset_transition_payload_safe(payload)
    return payload


def render_reset_transition_apply_markdown(
    evidence: ResetTransitionApplyEvidence,
) -> str:
    export_reset_transition_apply_json(evidence)
    applied = evidence.status is ResetTransitionApplyStatus.RESET_APPLIED
    lines = [
        "# P9I RESET Transition Apply",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Close apply: `{evidence.close_apply_id}`",
        f"- Confirm authorization: `{evidence.confirm_authorization_id}`",
        f"- Confirm candidate: `{evidence.confirm_candidate_id}`",
        f"- Rollback apply: `{evidence.rollback_apply_id}`",
        f"- Request authorization: `{evidence.request_authorization_id}`",
        f"- Monitoring candidate: `{evidence.monitoring_candidate_id}` "
        f"(summary `{evidence.summary_id}`)",
        f"- Source activation transition: `{evidence.source_activation_transition_id}`",
        f"- Current head transition: `{evidence.current_activation_transition_id}`",
        f"- Applied transition: `{evidence.applied_transition_id or 'NONE'}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Source gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Applier: `{evidence.applier_operator_name}`",
        f"- Approvers: {', '.join(evidence.approver_names)}",
        f"- Authorization expires at: `{evidence.authorization_expires_at.isoformat()}`",
        f"- Observed state: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        f"- Resulting state: **{evidence.resulting_activation_state.value if evidence.resulting_activation_state else 'UNCHANGED'}**"
        + (
            f" ({evidence.resulting_output_mode.value})"
            if evidence.resulting_output_mode
            else ""
        ),
        f"- Binding verified: `{str(evidence.activation_binding_verified).lower()}`",
        f"- Still authorized: `{str(evidence.authorization_still_authorized).lower()}`",
        f"- Close still closed: `{str(evidence.close_still_closed).lower()}`",
        f"- Head is P9D CONFIRM_ROLLBACK: "
        f"`{str(evidence.head_is_confirm_rollback).lower()}`",
        f"- Within TTL: `{str(evidence.authorization_within_ttl).lower()}`",
        f"- Transition applied: `{str(evidence.transition_applied).lower()}`",
        f"- Reset applied: `{str(evidence.reset_applied).lower()}`",
        f"- Network calls: `{evidence.network_calls}`",
        "- Rollback executed: false",
        "- Rollback execution allowed: false",
        "- Candidate selection replacement allowed: false",
        "- Ranking application / replacement allowed: false / false",
        "- Order / OMS / KIS path touched: no",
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
                "The P8U activation journal advanced ROLLED_BACK -> DISABLED "
                "(output mode NONE) via the P8U machine. This prepares a new "
                "rollout cycle only: no system rollback was executed, no candidate "
                "selection was replaced, and no order, OMS or KIS path was touched."
                if applied
                else (
                    "The RESET transition was NOT applied. The P8U journal is "
                    "unchanged. No system rollback was executed and no ranking was "
                    "replaced."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
