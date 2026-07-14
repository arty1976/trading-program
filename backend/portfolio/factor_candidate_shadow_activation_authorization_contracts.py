"""P9R no-apply and secret-safe shadow-activation authorization contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    REQUIRED_ACTIVATION_STATE,
    REQUIRED_OUTPUT_MODE,
    SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS,
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationEvidence,
    ShadowActivationAuthorizationGovernanceMode,
    ShadowActivationAuthorizationLifecycle,
    ShadowActivationAuthorizationStatus,
    shadow_activation_authorization_action_fingerprint,
    shadow_activation_authorization_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    assert_shadow_activation_ready_candidate,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessEvidence,
    StoredShadowActivationReadiness,
)


class ShadowActivationAuthorizationContractError(RuntimeError):
    """Raised when P9R input or output violates the authorization boundary."""


_FALSE_ONLY_FIELDS = set(SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS)


def assert_shadow_activation_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise ShadowActivationAuthorizationContractError("P9R_UNSAFE_PAYLOAD") from exc


def assert_shadow_activation_authorization_action_safe(
    action: ShadowActivationAuthorizationAction,
) -> None:
    try:
        validated = ShadowActivationAuthorizationAction.model_validate(
            action.model_dump(mode="python")
        )
        assert_shadow_activation_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except ShadowActivationAuthorizationContractError:
        raise
    except Exception as exc:
        raise ShadowActivationAuthorizationContractError("P9R_ACTION_UNSAFE") from exc
    if (
        shadow_activation_authorization_action_fingerprint(action)
        != action.output_fingerprint
    ):
        raise ShadowActivationAuthorizationContractError(
            "P9R_ACTION_FINGERPRINT_MISMATCH"
        )
    if action.shadow_activation_authorized or action.network_calls:
        raise ShadowActivationAuthorizationContractError("P9R_NO_APPLY_VIOLATION")


def assert_shadow_activation_authorization_safe(
    evidence: ShadowActivationAuthorizationEvidence,
) -> None:
    try:
        validated = ShadowActivationAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_shadow_activation_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except ShadowActivationAuthorizationContractError:
        raise
    except Exception as exc:
        raise ShadowActivationAuthorizationContractError("P9R_EVIDENCE_UNSAFE") from exc
    if (
        shadow_activation_authorization_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise ShadowActivationAuthorizationContractError(
            "P9R_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        getattr(evidence, key) for key in SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS
    ):
        raise ShadowActivationAuthorizationContractError("P9R_NO_APPLY_VIOLATION")


def assert_shadow_activation_authorized(
    evidence: ShadowActivationAuthorizationEvidence,
) -> None:
    """Downstream guard: permission for a future P9S apply attempt only.

    P9R never applies ``ACTIVATE_SHADOW``; passing this contract authorizes a later
    phase to *attempt* it after repeating every check against fresh sources.
    """
    assert_shadow_activation_authorization_safe(evidence)
    if (
        evidence.status
        is not ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
    ):
        raise ShadowActivationAuthorizationContractError("P9R_NOT_AUTHORIZED")
    if evidence.lifecycle is not ShadowActivationAuthorizationLifecycle.AUTHORIZED:
        raise ShadowActivationAuthorizationContractError("P9R_LIFECYCLE_NOT_AUTHORIZED")
    if not evidence.shadow_activation_authorized:
        raise ShadowActivationAuthorizationContractError("P9R_NOT_AUTHORIZED")
    if (
        evidence.governance_mode
        is not ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    ):
        raise ShadowActivationAuthorizationContractError("P9R_GOVERNANCE_MODE_INVALID")
    if evidence.required_operator_count != 1:
        raise ShadowActivationAuthorizationContractError("P9R_OPERATOR_COUNT_INVALID")
    if evidence.completed_confirmation_count != evidence.required_confirmation_count:
        raise ShadowActivationAuthorizationContractError("P9R_CONFIRMATION_COUNT_INVALID")
    if (
        evidence.initiated_by_principal_id is None
        or evidence.confirmed_by_principal_id is None
        or evidence.initiated_by_principal_id != evidence.confirmed_by_principal_id
        or evidence.initiated_by_principal_id
        != evidence.designated_operator_principal_id
    ):
        raise ShadowActivationAuthorizationContractError("P9R_PRINCIPAL_MISMATCH")
    if not evidence.same_principal_verified:
        raise ShadowActivationAuthorizationContractError("P9R_PRINCIPAL_NOT_VERIFIED")
    if not evidence.cooldown_satisfied:
        raise ShadowActivationAuthorizationContractError("P9R_COOLDOWN_NOT_SATISFIED")
    if not evidence.authorization_within_ttl:
        raise ShadowActivationAuthorizationContractError("P9R_AUTHORIZATION_EXPIRED")
    if evidence.rejected_by_principal_id is not None:
        raise ShadowActivationAuthorizationContractError("P9R_AUTHORIZATION_REJECTED")
    if evidence.withdrawn_by_principal_id is not None:
        raise ShadowActivationAuthorizationContractError("P9R_AUTHORIZATION_WITHDRAWN")
    if not evidence.readiness_verified:
        raise ShadowActivationAuthorizationContractError("P9R_READINESS_NOT_VERIFIED")
    if not evidence.activation_binding_verified:
        raise ShadowActivationAuthorizationContractError("P9R_BINDING_NOT_VERIFIED")
    if not evidence.source_gate_verified:
        raise ShadowActivationAuthorizationContractError("P9R_SOURCE_GATE_NOT_VERIFIED")
    if not evidence.lineage_verified:
        raise ShadowActivationAuthorizationContractError("P9R_LINEAGE_NOT_VERIFIED")
    if (
        evidence.observed_activation_state is not REQUIRED_ACTIVATION_STATE
        or evidence.observed_output_mode is not REQUIRED_OUTPUT_MODE
    ):
        raise ShadowActivationAuthorizationContractError("P9R_ACTIVATION_STATE_DRIFT")
    if (
        evidence.arm_dry_run_transition_id is None
        or evidence.observed_activation_head != evidence.arm_dry_run_transition_id
    ):
        raise ShadowActivationAuthorizationContractError("P9R_ACTIVATION_HEAD_DRIFT")


def readiness_source_from_stored(
    stored: StoredShadowActivationReadiness,
) -> ShadowActivationReadinessEvidence:
    """Accept only a currently clean P9Q readiness candidate as the P9R source."""
    try:
        assert_shadow_activation_ready_candidate(stored)
    except Exception as exc:
        raise ShadowActivationAuthorizationContractError(
            "P9R_READINESS_NOT_READY"
        ) from exc
    return stored.evidence


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9R permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
