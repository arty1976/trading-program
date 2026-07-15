"""P9U secret-safe exports for the dual-write capture readiness gate."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    assert_shadow_dual_write_capture_readiness_payload_safe,
    assert_shadow_dual_write_capture_readiness_persistable,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION,
    ShadowDualWriteCaptureReadinessStatus,
    StoredShadowDualWriteCaptureReadiness,
)


class ShadowDualWriteCaptureReadinessExportError(RuntimeError):
    """Raised when a P9U export would be unsafe."""


READY_NOTICE = (
    "DUAL_WRITE_CAPTURE_READY_CANDIDATE is readiness evidence only. No capture session "
    "has started, P8V/P8W have not executed, legacy ranking remains authoritative, and "
    "no order path is open. It does not authorize or execute capture."
)

SINGLE_OPERATOR_NOTICE = (
    "This system is operated by one real decision-maker/operator. P9U does not require "
    "or simulate a second operator, and an ACK is not capture authorization."
)


def export_stored_shadow_dual_write_capture_readiness_json(
    stored: StoredShadowDualWriteCaptureReadiness,
) -> dict[str, Any]:
    try:
        assert_shadow_dual_write_capture_readiness_persistable(stored.evidence)
    except Exception as exc:
        raise ShadowDualWriteCaptureReadinessExportError("P9U_EXPORT_UNSAFE") from exc

    evidence = stored.evidence
    payload = {
        "schema_version": SHADOW_DUAL_WRITE_CAPTURE_READINESS_SCHEMA_VERSION,
        "readiness_status": stored.evidence_status.value,
        "ready_notice": READY_NOTICE,
        "single_operator_notice": SINGLE_OPERATOR_NOTICE,
        "governance_mode": evidence.governance_mode,
        "one_real_operator": True,
        "second_operator_required": False,
        "co_operator_present": False,
        "shadow_activation_apply_id": evidence.shadow_activation_apply_id,
        "shadow_activation_transition_id": evidence.shadow_activation_transition_id,
        "shadow_activation_close_status": (
            stored.source_close_status or evidence.shadow_activation_close_status
        ),
        "shadow_activation_authorization_id": (
            evidence.shadow_activation_authorization_id
        ),
        "shadow_activation_readiness_id": evidence.shadow_activation_readiness_id,
        "designated_operator_principal_id": (
            evidence.designated_operator_principal_id
        ),
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "policy_fingerprint": evidence.policy_fingerprint,
        "observed_activation_state": (
            evidence.observed_activation_state.value
            if evidence.observed_activation_state is not None
            else None
        ),
        "observed_output_mode": (
            evidence.observed_output_mode.value
            if evidence.observed_output_mode is not None
            else None
        ),
        "observed_activation_head": evidence.observed_activation_head,
        "applied_transition_is_current_head": (
            evidence.applied_transition_is_current_head
        ),
        "shadow_currently_active": evidence.shadow_currently_active,
        "live_fork_detected": evidence.live_fork_detected,
        "capture_schema_version": evidence.capture_schema_version,
        "shadow_output_schema_version": evidence.shadow_output_schema_version,
        "comparison_schema_version": evidence.comparison_schema_version,
        "capture_policy_fingerprint": evidence.capture_policy_fingerprint,
        "capture_bound_transition_id": evidence.capture_bound_transition_id,
        "capture_contract_verified": evidence.capture_contract_verified,
        "capture_schema_verified": evidence.capture_schema_verified,
        "capture_policy_verified": evidence.capture_policy_verified,
        "p9t_close_verified": evidence.p9t_close_verified,
        "p8u_live_replay_verified": evidence.p8u_live_replay_verified,
        "governance_verified": evidence.governance_verified,
        "source_gate_verified": evidence.source_gate_verified,
        "lineage_verified": evidence.lineage_verified,
        "capture_readiness_candidate": evidence.capture_readiness_candidate,
        "reason_codes": list(evidence.reason_codes),
        "lineage": [item.model_dump(mode="json") for item in stored.lineage],
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        # Safety guarantees.
        "capture_authorized": False,
        "capture_started": False,
        "capture_execution_started": False,
        "p8v_called": False,
        "p8w_called": False,
        "shadow_output_consumed": False,
        "adopted_ranking_authoritative": False,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
    }
    assert_shadow_dual_write_capture_readiness_payload_safe(payload)
    return payload


def render_stored_shadow_dual_write_capture_readiness_markdown(
    stored: StoredShadowDualWriteCaptureReadiness,
) -> str:
    export_stored_shadow_dual_write_capture_readiness_json(stored)
    evidence = stored.evidence
    ready = (
        stored.evidence_status
        is ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE
    )
    lines = [
        "# P9U SHADOW_ACTIVE Dual-Write Capture Readiness Gate",
        "",
        f"- Readiness: `{evidence.readiness_id}`",
        f"- Current readiness status: **{stored.evidence_status.value}**",
        f"- Governance mode: **{evidence.governance_mode}**",
        "",
        "## Governance",
        "",
        SINGLE_OPERATOR_NOTICE,
        "",
        f"- Designated operator principal: "
        f"`{evidence.designated_operator_principal_id}`",
        f"- Second operator required: `false`",
        f"- Co-operator present: `false`",
        f"- Governance proof: `{evidence.governance_proof_fingerprint or 'NONE'}`",
        "",
        "## P9T close consumed",
        "",
        f"- P9S apply (SATE): `{evidence.shadow_activation_apply_id}`",
        f"- P9T close status: "
        f"`{stored.source_close_status or evidence.shadow_activation_close_status}`",
        f"- Applied ACTIVATE_SHADOW CRAT: "
        f"`{evidence.shadow_activation_transition_id or 'NONE'}`",
        f"- P9R authorization: `{evidence.shadow_activation_authorization_id}`",
        f"- P9Q readiness: `{evidence.shadow_activation_readiness_id}`",
        "",
        "## Current live P8U state",
        "",
        f"- Observed state: "
        f"**{evidence.observed_activation_state.value if evidence.observed_activation_state else 'UNKNOWN'}**",
        f"- Observed output mode: "
        f"**{evidence.observed_output_mode.value if evidence.observed_output_mode else 'UNKNOWN'}**",
        f"- Observed head: `{evidence.observed_activation_head or 'UNKNOWN'}`",
        f"- Applied CRAT is current head: "
        f"`{_flag(evidence.applied_transition_is_current_head)}`",
        f"- Shadow currently active: `{_flag(evidence.shadow_currently_active)}`",
        f"- Live fork detected: `{_flag(evidence.live_fork_detected)}`",
        "",
        "## Capture prerequisites (validation-only)",
        "",
        f"- Shadow-output schema: `{evidence.shadow_output_schema_version}`",
        f"- Capture schema: `{evidence.capture_schema_version}`",
        f"- Comparison schema: `{evidence.comparison_schema_version}`",
        f"- Capture policy fingerprint: "
        f"`{evidence.capture_policy_fingerprint or 'NONE'}`",
        f"- Capture bound CRAT: `{evidence.capture_bound_transition_id or 'NONE'}`",
        f"- Capture contract verified: `{_flag(evidence.capture_contract_verified)}`",
        f"- Capture schema verified: `{_flag(evidence.capture_schema_verified)}`",
        f"- Capture policy verified: `{_flag(evidence.capture_policy_verified)}`",
        "",
        "## Reviews",
        "",
    ]
    if stored.reviews:
        lines.extend(
            f"- `{item.decision.value}` by `{item.operator_principal_id}`: {item.reason}"
            for item in stored.reviews
        )
    else:
        lines.append("- (none)")

    lines.extend(
        [
            "",
            "## Safety",
            "",
            READY_NOTICE,
            "",
            (
                "This readiness is currently a READY candidate."
                if ready
                else f"This readiness is NOT a READY candidate "
                f"({stored.evidence_status.value})."
            ),
            "",
            f"- Network calls: `{evidence.network_calls}`",
            "- Capture authorized: false",
            "- Capture / P8V / P8W executed: false",
            "- Shadow output consumed: false",
            "- Adopted ranking authoritative: false",
            "- Ranking / candidate / target-weight replacement allowed: false",
            "- Order / OMS / KIS / broker path allowed: false",
            "",
        ]
    )
    return "\n".join(lines)


def _flag(value: bool) -> str:
    return str(value).lower()
