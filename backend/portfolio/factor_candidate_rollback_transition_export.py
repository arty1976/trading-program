"""P9A secret-safe rollback transition-apply exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    assert_rollback_transition_apply_safe,
    assert_rollback_transition_payload_safe,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyEvidence,
    RollbackTransitionApplyStatus,
)


def export_rollback_transition_apply_json(
    evidence: RollbackTransitionApplyEvidence,
) -> dict[str, Any]:
    assert_rollback_transition_apply_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "rollback_transition_apply": evidence.model_dump(mode="json"),
        # The journal may have advanced; nothing else did.
        "rollback_executed": False,
        "rollback_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "order_oms_kis_calls": 0,
    }
    assert_rollback_transition_payload_safe(payload)
    return payload


def render_rollback_transition_apply_markdown(
    evidence: RollbackTransitionApplyEvidence,
) -> str:
    export_rollback_transition_apply_json(evidence)
    applied = evidence.status is RollbackTransitionApplyStatus.ROLLBACK_REQUESTED_APPLIED
    lines = [
        "# P9A REQUEST_ROLLBACK Transition Apply",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Candidate: `{evidence.candidate_id}` (summary `{evidence.summary_id}`)",
        f"- Source transition: `{evidence.source_transition_id}`",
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
        f"- Within TTL: `{str(evidence.authorization_within_ttl).lower()}`",
        f"- Transition applied: `{str(evidence.transition_applied).lower()}`",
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
                "The P8U activation journal advanced SHADOW_ACTIVE -> "
                "ROLLBACK_REQUESTED (output mode LEGACY_ONLY) via the P8U machine. "
                "This is a state-machine record only: no system rollback was "
                "executed, no candidate selection was replaced, and no order, OMS "
                "or KIS path was touched."
                if applied
                else (
                    "The transition was NOT applied. The P8U journal is unchanged. "
                    "No system rollback was executed and no ranking was replaced."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)
