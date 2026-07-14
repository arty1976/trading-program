"""P9P secret-safe JSON/Markdown exports for stored P9M authorizations."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
    export_new_rollout_start_authorization_json,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NEW_ROLLOUT_START_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION,
    StoredNewRolloutStartAuthorization,
)


class NewRolloutStartAuthorizationPersistenceExportError(RuntimeError):
    """Raised when P9P export payloads are unsafe."""


def export_stored_new_rollout_start_authorization_json(
    stored: StoredNewRolloutStartAuthorization,
) -> dict[str, Any]:
    try:
        assert_new_rollout_start_authorization_safe(stored.evidence)
    except Exception as exc:
        raise NewRolloutStartAuthorizationPersistenceExportError(
            "P9P_EXPORT_UNSAFE"
        ) from exc
    payload = export_new_rollout_start_authorization_json(stored.evidence)
    snapshot = stored.snapshot
    consumption = stored.consumption
    payload["new_rollout_start_authorization_persistence"] = {
        "schema_version": NEW_ROLLOUT_START_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION,
        "source_evidence_schema_version": stored.evidence.schema_version,
        "evidence_status": stored.evidence_status.value,
        "readiness_current_status": stored.readiness_current_status,
        "arm_dry_run_apply_blocked": True,
        "shadow_activation_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_network_calls": 0,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
        "shadow_activated": False,
        "rollback_executed": False,
        "snapshot": {
            "snapshot_prefix_length": snapshot.snapshot_prefix_length,
            "snapshot_action_count": snapshot.snapshot_action_count,
            "total_action_count": snapshot.total_action_count,
            "post_evidence_action_count": snapshot.post_evidence_action_count,
            "revoked_after_evidence": snapshot.revoked_after_evidence,
            "revoking_action_id": snapshot.revoking_action_id,
            "revoking_operator_name": snapshot.revoking_operator_name,
            "revoking_action_type": (
                snapshot.revoking_action_type.value
                if snapshot.revoking_action_type
                else None
            ),
            "revoking_action_timestamp": (
                snapshot.revoking_action_timestamp.isoformat()
                if snapshot.revoking_action_timestamp
                else None
            ),
        },
        "authorization_actions": [
            {
                "sequence_index": action.sequence_index,
                "action_id": action.action_id,
                "previous_action_id": action.previous_action_id,
                "readiness_id": action.readiness_id,
                "action": action.operator_action.action.value,
                "operator_name": action.operator_action.operator_name,
                "recorded_at": action.operator_action.recorded_at.isoformat(),
                "post_evidence": index >= snapshot.snapshot_prefix_length,
            }
            for index, action in enumerate(stored.actions)
        ],
        "authorization_time_activation_lineage": [
            {
                "sequence_index": transition.sequence_index,
                "transition_id": transition.transition_id,
                "previous_transition_id": transition.previous_transition_id,
                "action": transition.action.value,
                "from_state": transition.from_state.value,
                "to_state": transition.to_state.value,
                "output_mode": transition.output_mode.value,
                "adoption_id": transition.adoption_id,
                "source_gate_id": transition.source_gate_id,
            }
            for transition in stored.activation_lineage
        ],
        "consumption": consumption.model_dump(mode="json"),
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_new_rollout_start_authorization_markdown(
    stored: StoredNewRolloutStartAuthorization,
) -> str:
    export_stored_new_rollout_start_authorization_json(stored)
    evidence = stored.evidence
    snapshot = stored.snapshot
    consumption = stored.consumption
    lines = [
        "# P9P New Rollout Start Authorization Persistence Review",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Current authorization status: **{stored.evidence_status.value}**",
        f"- P9L readiness / NRRE: `{evidence.readiness_id}`",
        f"- P9J RESET apply / RSTE: `{evidence.reset_apply_id}`",
        f"- P9K RESET authorization / RSAE: `{evidence.reset_authorization_id}`",
        f"- P9E rollback close / CTAE: `{evidence.rollback_close_id}`",
        f"- P9D CONFIRM_ROLLBACK CRAT: `{evidence.confirm_transition_id}`",
        f"- P9I RESET CRAT: `{evidence.reset_transition_id}`",
        f"- Observed authorization-time P8U: "
        f"**{evidence.observed_activation_state.value}** "
        f"({evidence.observed_output_mode.value})",
        f"- Approvals: `{evidence.approval_count}/{evidence.required_approvals}`",
        f"- First approved at: "
        f"`{evidence.first_approved_at.isoformat() if evidence.first_approved_at else 'NONE'}`",
        f"- Expires at: "
        f"`{evidence.expires_at.isoformat() if evidence.expires_at else 'NONE'}`",
        f"- Readiness current status: `{stored.readiness_current_status or 'UNKNOWN'}`",
        "- Transition applied by P9P: false",
        "- ARM_DRY_RUN applied by P9P: false",
        "- Shadow activation by P9P: false",
        "- Ranking / candidate / target-weight replacement allowed: false",
        "- Order / OMS / KIS / broker / network path allowed: false",
        "",
        "## Snapshot Position",
        "",
        f"- Snapshot prefix length: `{snapshot.snapshot_prefix_length}`",
        f"- Total action count: `{snapshot.total_action_count}`",
        f"- Post-evidence actions: `{snapshot.post_evidence_action_count}`",
        f"- Revoked after evidence: `{str(snapshot.revoked_after_evidence).lower()}`",
    ]
    if snapshot.revoked_after_evidence:
        lines.append(
            f"- Revoked by **{snapshot.revoking_action_type.value}** from "
            f"`{snapshot.revoking_operator_name}` (`{snapshot.revoking_action_id}`)"
        )
    lines.extend(
        [
            "",
            "## P9M NSAA Authorization Journal",
            "",
            "| Seq | Action | Operator | Recorded at | Post-evidence |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {action.sequence_index} | {action.operator_action.action.value} | "
        f"{action.operator_action.operator_name} | "
        f"{action.operator_action.recorded_at.isoformat()} | "
        f"{str(index >= snapshot.snapshot_prefix_length).lower()} |"
        for index, action in enumerate(stored.actions)
    )
    lines.extend(
        [
            "",
            "## Authorization-Time P8U Lineage",
            "",
            "| Seq | Transition | Action | From to | Output |",
            "|---:|---|---|---|---|",
        ]
    )
    lines.extend(
        f"| {transition.sequence_index} | `{transition.transition_id}` | "
        f"{transition.action.value} | {transition.from_state.value} to "
        f"{transition.to_state.value} | {transition.output_mode.value} |"
        for transition in stored.activation_lineage
    )
    lines.extend(
        [
            "",
            "## P9N/P9O Consumption",
            "",
            f"- Consumed by ARM_DRY_RUN apply: "
            f"`{str(consumption.consumed_by_arm_dry_run_apply).lower()}`",
            f"- Consumed apply: `{consumption.consumed_apply_id or 'NONE'}`",
            f"- Consumed transition: `{consumption.consumed_transition_id or 'NONE'}`",
            f"- Authorization valid at apply: "
            f"`{str(consumption.authorization_valid_at_apply).lower()}`",
            f"- Expired before apply: "
            f"`{str(consumption.authorization_expired_before_apply).lower()}`",
            f"- Expired after apply: "
            f"`{str(consumption.authorization_expired_after_apply).lower()}`",
            f"- Revoked before apply: "
            f"`{str(consumption.authorization_revoked_before_apply).lower()}`",
            f"- Revoked after apply: "
            f"`{str(consumption.authorization_revoked_after_apply).lower()}`",
            "",
            "P9P stores and audits a P9M authorization record. It does not apply "
            "ARM_DRY_RUN or ACTIVATE_SHADOW, does not authorize ranking "
            "replacement, and does not create or submit any order. A validly "
            "consumed authorization may later expire or be withdrawn; that later "
            "audit fact does not erase the immutable P8U ARM_DRY_RUN transition.",
            "",
        ]
    )
    return "\n".join(lines)
