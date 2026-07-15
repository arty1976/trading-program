"""P9T secret-safe exports for the persisted ACTIVATE_SHADOW transition review."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    assert_shadow_activation_payload_safe,
    assert_shadow_activation_transition_persistable,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION,
    ShadowActivationTransitionPersistenceStatus,
    StoredShadowActivationTransitionApply,
)


class ShadowActivationTransitionExportError(RuntimeError):
    """Raised when a P9T export would be unsafe."""


CLOSED_NOTICE = (
    "SHADOW_ACTIVATION_TRANSITION_CLOSED means the ACTIVATE_SHADOW transition was "
    "validly applied, persisted, and independently replayed. It does not mean adopted "
    "ranking is authoritative, ranking was replaced, or orders are allowed."
)

SINGLE_OPERATOR_NOTICE = (
    "This system is operated by one real decision-maker/operator. P9T independently "
    "verified that the same canonical principal performed P9R INITIATE, P9R CONFIRM, "
    "and the P9S APPLY. No second operator was generated, simulated, or inferred."
)


def export_stored_shadow_activation_transition_json(
    stored: StoredShadowActivationTransitionApply,
) -> dict[str, Any]:
    try:
        assert_shadow_activation_transition_persistable(stored.evidence)
    except Exception as exc:
        raise ShadowActivationTransitionExportError("P9T_EXPORT_UNSAFE") from exc

    evidence = stored.evidence
    proof = stored.governance_proof
    payload = {
        "schema_version": SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION,
        "evidence_status": stored.evidence_status.value,
        "closed_notice": CLOSED_NOTICE,
        "single_operator_notice": SINGLE_OPERATOR_NOTICE,
        "governance_mode": evidence.governance_mode.value,
        "one_real_operator": True,
        "second_operator_required": False,
        "co_operator_present": False,
        "readiness_current_status": (
            stored.readiness_current_status.value
            if stored.readiness_current_status is not None
            else None
        ),
        "activate_shadow_transition_apply": evidence.model_dump(mode="json"),
        "authorization": stored.authorization.model_dump(mode="json"),
        "live": stored.live.model_dump(mode="json"),
        "governance_proof": proof.model_dump(mode="json") if proof else None,
        "transition_lineage": [
            {
                "sequence_index": item.sequence_index,
                "transition_id": item.transition_id,
                "schema_version": item.schema_version,
                "previous_transition_id": item.previous_transition_id,
                "action": item.action.value,
                "from_state": item.from_state.value,
                "to_state": item.to_state.value,
                "output_mode": item.output_mode.value,
                "governance_mode": (
                    item.governance_mode.value
                    if item.governance_mode is not None
                    else None
                ),
                "has_co_operator": item.co_operator_action is not None,
                "transition_fingerprint": item.output_fingerprint,
            }
            for item in stored.transition_lineage
        ],
        "authorization_lineage": [
            {
                "sequence_index": item.sequence_index,
                "action_id": item.action_id,
                "previous_action_id": item.previous_action_id,
                "action": item.operator_action.action.value,
                "operator_principal_id": item.operator_action.operator_principal_id,
                "recorded_at": item.operator_action.recorded_at.isoformat(),
                "action_fingerprint": item.output_fingerprint,
            }
            for item in stored.authorization_lineage
        ],
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "adopted_ranking_authoritative": False,
        "capture_execution_started": False,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
        "p8u_machine_called": False,
        "p8u_journal_appended": False,
        "shaa_journal_appended": False,
    }
    assert_shadow_activation_payload_safe(payload)
    return payload


def render_stored_shadow_activation_transition_markdown(
    stored: StoredShadowActivationTransitionApply,
) -> str:
    export_stored_shadow_activation_transition_json(stored)
    evidence = stored.evidence
    proof = stored.governance_proof
    live = stored.live
    auth = stored.authorization
    closed = (
        stored.evidence_status
        is ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
    )

    lines = [
        "# P9T ACTIVATE_SHADOW Transition Persistence Review",
        "",
        f"- Apply: `{evidence.apply_id}`",
        f"- Historical apply result: **{evidence.status.value}**",
        f"- Current close status: **{stored.evidence_status.value}**",
        f"- Governance mode: **{evidence.governance_mode.value}**",
        "",
        "## Governance",
        "",
        SINGLE_OPERATOR_NOTICE,
        "",
        f"- Designated operator principal: "
        f"`{evidence.designated_operator_principal_id}`",
        f"- Apply operator principal: `{evidence.apply_operator_principal_id}`",
        f"- Second operator required: `false`",
        f"- Co-operator present: `false`",
        f"- INITIATE action: `{evidence.initiate_action_id or 'NONE'}`",
        f"- CONFIRM action: `{evidence.confirm_action_id or 'NONE'}`",
        f"- Governance proof: `{proof.proof_fingerprint if proof else 'NONE'}`",
        f"- Cooldown satisfied: `{_flag(evidence.cooldown_satisfied)}`",
        f"- Within TTL at apply: `{_flag(evidence.authorization_within_ttl)}`",
        "",
        "## P9R SHAA authorization replay",
        "",
        f"- Snapshot prefix length: `{auth.snapshot_prefix_length}`",
        f"- Snapshot actions: `{auth.snapshot_action_count}`",
        f"- Total actions: `{auth.total_action_count}`",
        f"- Post-apply actions: `{auth.post_apply_action_count}`",
        f"- Revoked after apply: `{_flag(auth.revoked_after_apply)}`",
        f"- Revoking action: `{auth.revoking_action_id or 'NONE'}` "
        f"({auth.revoking_action_type or 'NONE'})",
        f"- Authorization expired after apply: "
        f"`{_flag(auth.authorization_expired_after_apply)}` (informational)",
        "",
        "## P8U transition (mixed p8u.v1 / p8u.v2 replay)",
        "",
        f"- Source ARM_DRY_RUN CRAT: "
        f"`{evidence.source_arm_dry_run_transition_id or 'NONE'}`",
        f"- Applied ACTIVATE_SHADOW CRAT: "
        f"`{evidence.applied_transition_id or 'NONE'}`",
        f"- Resulting state: "
        f"**{evidence.resulting_activation_state.value if evidence.resulting_activation_state else 'NONE'}**",
        f"- Resulting output mode: "
        f"**{evidence.resulting_output_mode.value if evidence.resulting_output_mode else 'NONE'}**",
        f"- Stored lineage rows: `{len(stored.transition_lineage)}`",
        f"- Schema versions present: "
        f"`{sorted({item.schema_version for item in stored.transition_lineage})}`",
        "",
        "## Current live P8U state",
        "",
        f"- Live lineage supplied: `{_flag(live.live_lineage_supplied)}`",
        f"- Current state: "
        f"**{live.current_activation_state.value if live.current_activation_state else 'UNKNOWN'}**",
        f"- Current output mode: "
        f"**{live.current_output_mode.value if live.current_output_mode else 'UNKNOWN'}**",
        f"- Current head: `{live.current_activation_head or 'UNKNOWN'}`",
        f"- Applied CRAT is current head: "
        f"`{_flag(live.applied_transition_is_current_head)}`",
        f"- Shadow currently active: `{_flag(live.shadow_currently_active)}`",
        f"- Live chain descends from the applied transition: "
        f"`{_flag(live.live_lineage_descends_from_applied_transition)}`",
        "",
        "## Source status",
        "",
        f"- P9Q readiness current status: "
        f"`{stored.readiness_current_status.value if stored.readiness_current_status else 'UNKNOWN'}`",
        f"- P9Q readiness: `{evidence.readiness_id}`",
        f"- P9R authorization: `{evidence.authorization_id}`",
        f"- Adoption / P8T gate: `{evidence.adoption_id or 'NONE'}` / "
        f"`{evidence.source_gate_id or 'NONE'}`",
        "",
        "## Reviews",
        "",
    ]
    if stored.reviews:
        lines.extend(
            f"- `{item.decision.value}` by `{item.reviewer_principal_id}`: {item.reason}"
            for item in stored.reviews
        )
    else:
        lines.append("- (none)")

    lines.extend(
        [
            "",
            "## Safety",
            "",
            # The definition of CLOSED is stated unconditionally, so a reader of a
            # blocked or disputed export cannot mistake what a close would have meant.
            CLOSED_NOTICE,
            "",
            (
                "This apply is currently CLOSED."
                if closed
                else f"This apply is NOT currently closed "
                f"({stored.evidence_status.value})."
            ),
            "",
            f"- Network calls: `{evidence.network_calls}`",
            "- P8U machine called: false",
            "- P8U journal appended: false",
            "- SHAA journal appended: false",
            "- P8V/P8W capture started: false",
            "- Adopted ranking authoritative: false",
            "- Ranking / candidate / target-weight replacement allowed: false",
            "- Order / OMS / KIS / broker path allowed: false",
            "",
        ]
    )
    return "\n".join(lines)


def _flag(value: bool) -> str:
    return str(value).lower()
