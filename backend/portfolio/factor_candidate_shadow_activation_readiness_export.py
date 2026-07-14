"""P9Q secret-safe JSON/Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    assert_shadow_activation_readiness_persistable,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION,
    StoredShadowActivationReadiness,
)


class ShadowActivationReadinessExportError(RuntimeError):
    """Raised when a P9Q export payload is unsafe."""


_NOT_AUTHORIZATION = (
    "SHADOW_ACTIVATION_READY_CANDIDATE is not authorization to activate shadow "
    "mode and does not apply ACTIVATE_SHADOW. It only means ARM_DRY_RUN was "
    "validly applied and closed, the start authorization was valid at apply time, "
    "the live P8U head remains DRY_RUN_ARMED, bindings are consistent, and no "
    "current dispute or post-apply revocation prevents progression."
)


def export_stored_shadow_activation_readiness_json(
    stored: StoredShadowActivationReadiness,
) -> dict[str, Any]:
    try:
        assert_shadow_activation_readiness_persistable(stored.evidence)
    except Exception as exc:
        raise ShadowActivationReadinessExportError("P9Q_EXPORT_UNSAFE") from exc
    evidence = stored.evidence
    return {
        "shadow_activation_readiness": {
            "schema_version": SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION,
            "readiness_id": evidence.readiness_id,
            "recorded_status": evidence.readiness_status.value,
            "derived_status": stored.evidence_status.value,
            "evaluated_at": evidence.evaluated_at.isoformat(),
            "shadow_activation_ready_candidate": (
                evidence.shadow_activation_ready_candidate
            ),
            "p9o": {
                "arm_dry_run_apply_id": evidence.arm_dry_run_apply_id,
                "arm_dry_run_close_status": evidence.arm_dry_run_close_status.value,
                "arm_dry_run_transition_id": evidence.arm_dry_run_transition_id,
                "arm_dry_run_transition_closed": (
                    evidence.arm_dry_run_transition_closed
                ),
                "arm_dry_run_replay_verified": (
                    evidence.arm_dry_run_replay_verified
                ),
            },
            "p9p": {
                "authorization_id": evidence.new_rollout_start_authorization_id,
                "authorization_audit_verified": (
                    evidence.authorization_audit_verified
                ),
                "authorization_valid_at_apply": (
                    evidence.authorization_valid_at_apply
                ),
                "authorization_currently_expired": (
                    evidence.authorization_currently_expired
                ),
                "authorization_expired_after_apply": (
                    evidence.authorization_expired_after_apply
                ),
                "authorization_revoked_before_apply": (
                    evidence.authorization_revoked_before_apply
                ),
                "authorization_revoked_after_apply": (
                    evidence.authorization_revoked_after_apply
                ),
            },
            "historical_p9l": {
                "readiness_id": evidence.new_rollout_readiness_id,
                "historical_readiness_verified": (
                    evidence.historical_readiness_verified
                ),
            },
            "live_p8u": {
                "observed_activation_state": evidence.observed_activation_state.value,
                "observed_output_mode": evidence.observed_output_mode.value,
                "observed_activation_head": evidence.observed_activation_head,
                "activation_binding_verified": (
                    evidence.activation_binding_verified
                ),
            },
            "p8t_binding": {
                "source_gate_id": evidence.source_gate_id,
                "source_gate_fingerprint": evidence.source_gate_fingerprint,
                "adoption_id": evidence.adoption_id,
                "policy_fingerprint": evidence.policy_fingerprint,
                "source_gate_verified": evidence.source_gate_verified,
            },
            "proposed_transition": {
                "action": evidence.proposed_action.value,
                "from_state": evidence.proposed_from_state.value,
                "to_state": evidence.proposed_to_state.value,
                "output_mode": evidence.proposed_output_mode.value,
                "dual_operator_required": evidence.dual_operator_required,
                "required_transition_operators": (
                    evidence.required_transition_operators
                ),
            },
            "lineage": [
                {
                    "sequence_index": entry.sequence_index,
                    "lineage_type": entry.lineage_type.value,
                    "lineage_id": entry.lineage_id,
                    "fingerprint": entry.fingerprint,
                    "previous_lineage_id": entry.previous_lineage_id,
                }
                for entry in stored.lineage
            ],
            "reviews": [
                {
                    "review_id": review.review_id,
                    "operator_name": review.operator_name,
                    "decision": review.decision.value,
                    "reviewed_at": review.reviewed_at.isoformat(),
                }
                for review in stored.reviews
            ],
            "reason_codes": list(evidence.reason_codes),
            "missing_inputs": list(evidence.missing_inputs),
            "safety": {
                "transition_applied": False,
                "arm_dry_run_applied_by_p9q": False,
                "activate_shadow_applied": False,
                "shadow_activated": False,
                "rollout_started": False,
                "ranking_replacement_allowed": False,
                "candidate_selection_replacement_allowed": False,
                "target_weight_replacement_allowed": False,
                "order_oms_kis_broker_network_calls": 0,
            },
            "persisted_at": stored.persisted_at.isoformat(),
            "note": _NOT_AUTHORIZATION,
        }
    }


def render_stored_shadow_activation_readiness_markdown(
    stored: StoredShadowActivationReadiness,
) -> str:
    export_stored_shadow_activation_readiness_json(stored)
    evidence = stored.evidence
    lines = [
        "# P9Q Shadow Activation Readiness Gate",
        "",
        f"- Readiness: `{evidence.readiness_id}`",
        f"- Recorded status: **{evidence.readiness_status.value}**",
        f"- Derived status: **{stored.evidence_status.value}**",
        f"- Ready candidate: `{str(evidence.shadow_activation_ready_candidate).lower()}`",
        f"- P9O ARM_DRY_RUN apply: `{evidence.arm_dry_run_apply_id}` "
        f"(**{evidence.arm_dry_run_close_status.value}**)",
        f"- P9P authorization audit: "
        f"`{evidence.new_rollout_start_authorization_id}`",
        f"- Historical P9L readiness: `{evidence.new_rollout_readiness_id}`",
        f"- Live P8U head: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value}) "
        f"`{evidence.observed_activation_head or 'NONE'}`",
        f"- P8T gate / adoption / policy: `{evidence.source_gate_id or 'NONE'}` / "
        f"`{evidence.adoption_id}` / `{evidence.policy_fingerprint or 'NONE'}`",
        "",
        "## Proposed Future Transition",
        "",
        f"- Action: `{evidence.proposed_action.value}`",
        f"- State: `{evidence.proposed_from_state.value}` -> "
        f"`{evidence.proposed_to_state.value}`",
        f"- Output mode: `{evidence.proposed_output_mode.value}`",
        f"- Dual operator required: `{str(evidence.dual_operator_required).lower()}`",
        "",
        "## Verification",
        "",
        f"- ARM_DRY_RUN closed: "
        f"`{str(evidence.arm_dry_run_transition_closed).lower()}`",
        f"- ARM_DRY_RUN replay verified: "
        f"`{str(evidence.arm_dry_run_replay_verified).lower()}`",
        f"- Authorization valid at P9N apply: "
        f"`{str(evidence.authorization_valid_at_apply).lower()}`",
        f"- Authorization currently expired: "
        f"`{str(evidence.authorization_currently_expired).lower()}`",
        f"- Authorization expired after apply: "
        f"`{str(evidence.authorization_expired_after_apply).lower()}`",
        f"- Authorization revoked before apply: "
        f"`{str(evidence.authorization_revoked_before_apply).lower()}`",
        f"- Authorization revoked after apply: "
        f"`{str(evidence.authorization_revoked_after_apply).lower()}`",
        f"- Historical P9L verified: "
        f"`{str(evidence.historical_readiness_verified).lower()}`",
        f"- Source gate verified: "
        f"`{str(evidence.source_gate_verified).lower()}`",
        "",
        "## Source Lineage",
        "",
        "| Seq | Type | Id |",
        "|---:|---|---|",
    ]
    lines.extend(
        f"| {entry.sequence_index} | {entry.lineage_type.value} | `{entry.lineage_id}` |"
        for entry in stored.lineage
    )
    if stored.reviews:
        lines.extend(
            [
                "",
                "## Operator Reviews",
                "",
                "| Operator | Decision | Reviewed at |",
                "|---|---|---|",
            ]
        )
        lines.extend(
            f"| {review.operator_name} | {review.decision.value} | "
            f"{review.reviewed_at.isoformat()} |"
            for review in stored.reviews
        )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "- ACTIVATE_SHADOW applied: false",
            "- Shadow activated: false",
            "- Ranking / candidate / target-weight replacement allowed: false",
            "- Order / OMS / KIS / broker / network path allowed: false",
            "",
            _NOT_AUTHORIZATION,
            "",
        ]
    )
    return "\n".join(lines)
