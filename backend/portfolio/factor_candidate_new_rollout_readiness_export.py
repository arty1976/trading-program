"""P9L secret-safe JSON/Markdown exports for stored new-rollout readiness rows.

Every export restates, prominently, that ``NEW_ROLLOUT_READY_CANDIDATE`` is only a
readiness candidate -- never authorization to arm a dry run, activate shadow,
replace ranking, or submit an order.
"""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    assert_new_rollout_readiness_persistable,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NEW_ROLLOUT_READINESS_SCHEMA_VERSION,
    StoredNewRolloutReadiness,
)


class NewRolloutReadinessExportError(RuntimeError):
    """Raised when a P9L export payload is unsafe."""


_NOT_AUTHORIZATION = (
    "NEW_ROLLOUT_READY_CANDIDATE means the previous rollback/reset cycle is cleanly "
    "closed and the system may proceed to a future, separately authorized "
    "rollout-start phase (P9M). It is not authorization to ARM_DRY_RUN, "
    "ACTIVATE_SHADOW, replace ranking or candidate selection, or submit an order. "
    "P9L applies no transition, starts no rollout, and touches no OMS / KIS / broker "
    "/ network path."
)


def export_stored_new_rollout_readiness_json(
    stored: StoredNewRolloutReadiness,
) -> dict[str, Any]:
    try:
        assert_new_rollout_readiness_persistable(stored.evidence)
    except Exception as exc:
        raise NewRolloutReadinessExportError("P9L_EXPORT_UNSAFE") from exc
    evidence = stored.evidence
    return {
        "new_rollout_cycle_readiness": {
            "schema_version": NEW_ROLLOUT_READINESS_SCHEMA_VERSION,
            "readiness_id": evidence.readiness_id,
            "readiness_status": evidence.readiness_status.value,
            "derived_status": stored.evidence_status.value,
            "evaluated_at": evidence.evaluated_at.isoformat(),
            "new_rollout_ready_candidate": evidence.new_rollout_ready_candidate,
            "readiness_reason_codes": list(evidence.readiness_reason_codes),
            "sources": {
                "reset_apply_id": evidence.reset_apply_id,
                "reset_authorization_id": evidence.reset_authorization_id,
                "rollback_close_id": evidence.rollback_close_id,
                "confirm_authorization_id": evidence.confirm_authorization_id,
                "confirm_candidate_id": evidence.confirm_candidate_id,
                "rollback_apply_id": evidence.rollback_apply_id,
                "request_authorization_id": evidence.request_authorization_id,
                "monitoring_candidate_id": evidence.monitoring_candidate_id,
                "summary_id": evidence.summary_id,
                "reset_transition_id": evidence.reset_transition_id,
                "confirm_transition_id": evidence.confirm_transition_id,
                "source_transition_id": evidence.source_transition_id,
                "adoption_id": evidence.adoption_id,
                "source_gate_id": evidence.source_gate_id,
            },
            "observed_activation_state": evidence.observed_activation_state.value,
            "observed_output_mode": evidence.observed_output_mode.value,
            "reset_cycle_status": evidence.reset_cycle_status.value,
            "rollback_chain_close_status": evidence.rollback_chain_close_status.value,
            "authorization_snapshot_verified": evidence.authorization_snapshot_verified,
            "authorization_valid_at_apply": evidence.authorization_valid_at_apply,
            "authorization_currently_expired": evidence.authorization_currently_expired,
            "authorization_revoked_after_evidence": (
                evidence.authorization_revoked_after_evidence
            ),
            "revoking_action_id": evidence.revoking_action_id,
            "revoking_action_type": evidence.revoking_action_type,
            "activation_binding_verified": evidence.activation_binding_verified,
            "reset_replay_verified": evidence.reset_replay_verified,
            "rollback_close_replay_verified": evidence.rollback_close_replay_verified,
            "lineage": [
                {
                    "sequence_index": entry.sequence_index,
                    "lineage_type": entry.lineage_type.value,
                    "lineage_id": entry.lineage_id,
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
            "new_rollout_started": False,
            "transition_applied": False,
            "reset_applied": False,
            "dry_run_armed": False,
            "shadow_activated": False,
            "ranking_replacement_blocked": True,
            "candidate_selection_replacement_blocked": True,
            "order_oms_kis_network_calls": 0,
            "persisted_at": stored.persisted_at.isoformat(),
            "note": _NOT_AUTHORIZATION,
        }
    }


def render_stored_new_rollout_readiness_markdown(
    stored: StoredNewRolloutReadiness,
) -> str:
    export_stored_new_rollout_readiness_json(stored)
    evidence = stored.evidence
    lines = [
        "# P9L New Rollout Cycle Readiness Gate",
        "",
        f"- Readiness: `{evidence.readiness_id}`",
        f"- Recorded status: **{evidence.readiness_status.value}**",
        f"- Derived status: **{stored.evidence_status.value}**",
        f"- Ready candidate: `{str(evidence.new_rollout_ready_candidate).lower()}`",
        f"- P9J RESET close / RSTE: `{evidence.reset_apply_id}` "
        f"(**{evidence.reset_cycle_status.value}**)",
        f"- P9K RESET authorization / RSAE: `{evidence.reset_authorization_id}`",
        f"- P9E rollback close / CTAE: `{evidence.rollback_close_id}` "
        f"(**{evidence.rollback_chain_close_status.value}**)",
        f"- P9D CONFIRM CRAT: `{evidence.confirm_transition_id}`",
        f"- P9I RESET CRAT: `{evidence.reset_transition_id or 'NONE'}`",
        f"- Adoption / gate: `{evidence.adoption_id}` / "
        f"`{evidence.source_gate_id or 'NONE'}`",
        f"- Observed P8U head: **{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        "",
        "## Verification",
        "",
        f"- Authorization snapshot verified: "
        f"`{str(evidence.authorization_snapshot_verified).lower()}`",
        f"- Authorization valid at P9I apply: "
        f"`{str(evidence.authorization_valid_at_apply).lower()}`",
        f"- Authorization currently expired (informational): "
        f"`{str(evidence.authorization_currently_expired).lower()}`",
        f"- Authorization revoked after evidence: "
        f"`{str(evidence.authorization_revoked_after_evidence).lower()}`",
        f"- Activation binding verified: "
        f"`{str(evidence.activation_binding_verified).lower()}`",
        f"- RESET replay verified: `{str(evidence.reset_replay_verified).lower()}`",
        f"- Rollback close replay verified: "
        f"`{str(evidence.rollback_close_replay_verified).lower()}`",
    ]
    if evidence.authorization_revoked_after_evidence:
        lines.append(
            f"- Revoked by **{evidence.revoking_action_type}** "
            f"(`{evidence.revoking_action_id}`)"
        )
    lines.extend(
        [
            "",
            "## Source lineage",
            "",
            "| Seq | Type | Id |",
            "|---:|---|---|",
        ]
    )
    lines.extend(
        f"| {entry.sequence_index} | {entry.lineage_type.value} | `{entry.lineage_id}` |"
        for entry in stored.lineage
    )
    if stored.reviews:
        lines.extend(
            [
                "",
                "## Operator reviews",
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
            f"Reason codes: {', '.join(evidence.readiness_reason_codes)}",
            "",
            "- New rollout started: false",
            "- Transition applied: false",
            "- Dry run armed: false",
            "- Shadow activated: false",
            "- Ranking / candidate replacement allowed: false",
            "- Order / OMS / KIS / broker path allowed: false",
            "",
            _NOT_AUTHORIZATION,
            "",
        ]
    )
    return "\n".join(lines)
