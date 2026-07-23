"""P9V secret-safe dual-write capture authorization exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_dual_write_capture_authorization_contracts import (
    assert_dual_write_capture_authorization_action_safe,
    assert_dual_write_capture_authorization_payload_safe,
    assert_dual_write_capture_authorization_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION,
    DualWriteCaptureAuthorizationAction,
    DualWriteCaptureAuthorizationEvidence,
    DualWriteCaptureAuthorizationStatus,
)


SINGLE_OPERATOR_NOTICE = (
    "This authorization was produced by one real operator through two separate, "
    "time-separated actions. It is not a two-person approval. It does not start or "
    "execute dual-write capture."
)


def export_dual_write_capture_authorization_action_json(
    action: DualWriteCaptureAuthorizationAction,
) -> dict[str, Any]:
    assert_dual_write_capture_authorization_action_safe(action)
    payload = {
        "schema_version": action.schema_version,
        "dual_write_capture_authorization_action": action.model_dump(mode="json"),
        "governance_mode": action.governance_policy.governance_mode.value,
        "single_operator_two_step": True,
        "two_person_approval": False,
        "capture_authorization_granted": False,
        "capture_execution_blocked": True,
        "shadow_output_consumption_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "network_calls": 0,
        "dual_write_capture_authorized": False,
        "dual_write_capture_started": False,
        "p8v_called": False,
        "p8w_called": False,
    }
    assert_dual_write_capture_authorization_payload_safe(payload)
    return payload


def export_dual_write_capture_authorization_json(
    evidence: DualWriteCaptureAuthorizationEvidence,
) -> dict[str, Any]:
    assert_dual_write_capture_authorization_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "dual_write_capture_authorization": evidence.model_dump(mode="json"),
        "governance_mode": evidence.governance_mode.value,
        "single_operator_two_step": True,
        "two_person_approval": False,
        "single_operator_notice": SINGLE_OPERATOR_NOTICE,
        "future_p9w_may_attempt_capture": (
            evidence.status
            is DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
        ),
        "capture_execution_blocked": True,
        "capture_session_blocked": True,
        "capture_manifest_append_blocked": True,
        "capture_dataset_write_blocked": True,
        "shadow_output_consumption_blocked": True,
        "ranking_replacement_blocked": True,
        "candidate_selection_replacement_blocked": True,
        "target_weight_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "order_oms_kis_network_calls": 0,
        "capture_started": False,
        "dual_write_capture_started": False,
        "p8v_called": False,
        "p8w_called": False,
        "order_endpoint_called": False,
    }
    assert_dual_write_capture_authorization_payload_safe(payload)
    return payload


def export_dual_write_capture_authorization_state_json(state: Any) -> dict[str, Any]:
    payload = {
        "schema_version": DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION,
        "dual_write_capture_authorization_state": state.model_dump(mode="json"),
        "single_operator_two_step": True,
        "two_person_approval": False,
        "capture_execution_blocked": True,
        "ranking_replacement_blocked": True,
        "order_oms_kis_broker_blocked": True,
        "network_calls": 0,
        "dual_write_capture_authorized": False,
        "dual_write_capture_started": False,
        "p8v_called": False,
        "p8w_called": False,
    }
    assert_dual_write_capture_authorization_payload_safe(payload)
    return payload


def render_dual_write_capture_authorization_markdown(
    evidence: DualWriteCaptureAuthorizationEvidence,
) -> str:
    export_dual_write_capture_authorization_json(evidence)
    authorized = (
        evidence.status
        is DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
    )
    lines = [
        "# P9V Dual-Write Capture Authorization",
        "",
        f"- Authorization: `{evidence.authorization_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Lifecycle: **{evidence.lifecycle.value}**",
        f"- Governance mode: **{evidence.governance_mode.value}**",
        f"- Designated operator principal: "
        f"`{evidence.designated_operator_principal_id}`",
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
        "",
        "## Source status",
        "",
        f"- P9U readiness: `{evidence.readiness_id}`",
        f"- P9U readiness status: **{evidence.readiness_status}**",
        f"- Readiness verified: `{_flag(evidence.readiness_verified)}`",
        f"- Live P8U verified: `{_flag(evidence.live_activation_verified)}`",
        f"- P8V/P8W prerequisites verified: "
        f"`{_flag(evidence.capture_prerequisite_verified)}`",
        f"- Source gate verified: `{_flag(evidence.source_gate_verified)}`",
        f"- Lineage verified: `{_flag(evidence.lineage_verified)}`",
        "",
        "## Safety",
        "",
        f"- Network calls: `{evidence.network_calls}`",
        "- Capture started: false",
        "- P8V called: false",
        "- P8W called: false",
        "- Shadow output consumed: false",
        "- Ranking / candidate / target-weight replacement allowed: false",
        "- Order / OMS / KIS / broker path allowed: false",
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
                "DUAL_WRITE_CAPTURE_AUTHORIZED means only that a future P9W may "
                "attempt capture after another complete fresh validation. P8V/P8W "
                "were not called, no capture artifact was written, ranking remains "
                "unchanged, and no order path was opened."
                if authorized
                else (
                    "This evidence is NOT authorized for dual-write capture. No "
                    "operator may start capture on the strength of this evidence."
                )
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _stamp(value: Any) -> str:
    return value.isoformat() if value is not None else "NONE"


def _flag(value: bool) -> str:
    return "true" if value else "false"
