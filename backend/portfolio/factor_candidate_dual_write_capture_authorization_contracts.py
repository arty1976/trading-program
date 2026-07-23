"""P9V no-capture dual-write capture authorization contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS,
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    DualWriteCaptureAuthorizationAction,
    DualWriteCaptureAuthorizationEvidence,
    DualWriteCaptureAuthorizationGovernanceMode,
    DualWriteCaptureAuthorizationLifecycle,
    DualWriteCaptureAuthorizationStatus,
    dual_write_capture_authorization_action_fingerprint,
    dual_write_capture_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    assert_dual_write_capture_ready_candidate,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    ShadowDualWriteCaptureReadinessEvidence,
    StoredShadowDualWriteCaptureReadiness,
)


class DualWriteCaptureAuthorizationContractError(RuntimeError):
    """Raised when a P9V input or output violates the authorization boundary."""


_FALSE_ONLY_FIELDS = set(DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS)


def assert_dual_write_capture_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise DualWriteCaptureAuthorizationContractError(
            "P9V_UNSAFE_PAYLOAD"
        ) from exc


def assert_dual_write_capture_authorization_action_safe(
    action: DualWriteCaptureAuthorizationAction,
) -> None:
    try:
        validated = DualWriteCaptureAuthorizationAction.model_validate(
            action.model_dump(mode="python")
        )
        assert_dual_write_capture_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except DualWriteCaptureAuthorizationContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureAuthorizationContractError("P9V_ACTION_UNSAFE") from exc
    if (
        dual_write_capture_authorization_action_fingerprint(action)
        != action.output_fingerprint
    ):
        raise DualWriteCaptureAuthorizationContractError(
            "P9V_ACTION_FINGERPRINT_MISMATCH"
        )
    if action.dual_write_capture_authorized or action.network_calls:
        raise DualWriteCaptureAuthorizationContractError("P9V_NO_CAPTURE_VIOLATION")


def assert_dual_write_capture_authorization_safe(
    evidence: DualWriteCaptureAuthorizationEvidence,
) -> None:
    try:
        validated = DualWriteCaptureAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_dual_write_capture_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except DualWriteCaptureAuthorizationContractError:
        raise
    except Exception as exc:
        raise DualWriteCaptureAuthorizationContractError("P9V_EVIDENCE_UNSAFE") from exc
    if (
        dual_write_capture_authorization_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise DualWriteCaptureAuthorizationContractError(
            "P9V_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        getattr(evidence, key)
        for key in DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_NO_CAPTURE_VIOLATION")


def assert_dual_write_capture_authorized(
    evidence: DualWriteCaptureAuthorizationEvidence,
) -> None:
    """Downstream guard: permission for a future P9W capture attempt only."""
    assert_dual_write_capture_authorization_safe(evidence)
    if (
        evidence.status
        is not DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_NOT_AUTHORIZED")
    if evidence.lifecycle is not DualWriteCaptureAuthorizationLifecycle.AUTHORIZED:
        raise DualWriteCaptureAuthorizationContractError("P9V_LIFECYCLE_NOT_AUTHORIZED")
    if not evidence.dual_write_capture_authorized:
        raise DualWriteCaptureAuthorizationContractError("P9V_NOT_AUTHORIZED")
    if (
        evidence.governance_mode
        is not DualWriteCaptureAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_GOVERNANCE_MODE_INVALID")
    if evidence.required_operator_count != 1:
        raise DualWriteCaptureAuthorizationContractError("P9V_OPERATOR_COUNT_INVALID")
    if evidence.completed_confirmation_count != evidence.required_confirmation_count:
        raise DualWriteCaptureAuthorizationContractError("P9V_CONFIRMATION_COUNT_INVALID")
    if (
        evidence.initiated_by_principal_id is None
        or evidence.confirmed_by_principal_id is None
        or evidence.initiated_by_principal_id != evidence.confirmed_by_principal_id
        or evidence.initiated_by_principal_id
        != evidence.designated_operator_principal_id
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_PRINCIPAL_MISMATCH")
    if not evidence.same_principal_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_PRINCIPAL_NOT_VERIFIED")
    if not evidence.cooldown_satisfied:
        raise DualWriteCaptureAuthorizationContractError("P9V_COOLDOWN_NOT_SATISFIED")
    if not evidence.authorization_within_ttl:
        raise DualWriteCaptureAuthorizationContractError("P9V_AUTHORIZATION_EXPIRED")
    if evidence.rejected_by_principal_id is not None:
        raise DualWriteCaptureAuthorizationContractError("P9V_AUTHORIZATION_REJECTED")
    if evidence.withdrawn_by_principal_id is not None:
        raise DualWriteCaptureAuthorizationContractError("P9V_AUTHORIZATION_WITHDRAWN")
    if not evidence.readiness_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_READINESS_NOT_VERIFIED")
    if not evidence.live_activation_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_LIVE_NOT_VERIFIED")
    if not evidence.capture_prerequisite_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_CAPTURE_PREREQ_NOT_VERIFIED")
    if not evidence.source_gate_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_SOURCE_GATE_NOT_VERIFIED")
    if not evidence.lineage_verified:
        raise DualWriteCaptureAuthorizationContractError("P9V_LINEAGE_NOT_VERIFIED")
    if (
        evidence.observed_activation_state is not REQUIRED_ACTIVATION_STATE
        or evidence.observed_output_mode is not REQUIRED_OUTPUT_MODE
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_ACTIVATION_STATE_DRIFT")
    if (
        evidence.shadow_activation_transition_id is None
        or evidence.observed_activation_head != evidence.shadow_activation_transition_id
        or evidence.capture_bound_transition_id != evidence.shadow_activation_transition_id
    ):
        raise DualWriteCaptureAuthorizationContractError("P9V_BINDING_DRIFT")


def readiness_source_from_stored(
    stored: StoredShadowDualWriteCaptureReadiness,
) -> ShadowDualWriteCaptureReadinessEvidence:
    """Accept only a currently clean P9U readiness candidate as the P9V source."""
    try:
        assert_dual_write_capture_ready_candidate(stored)
    except Exception as exc:
        raise DualWriteCaptureAuthorizationContractError(
            "P9V_READINESS_NOT_READY"
        ) from exc
    return stored.evidence


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9V permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
