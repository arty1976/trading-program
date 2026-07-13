"""P9M no-apply and secret-safe new-rollout start authorization contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    assert_new_rollout_ready_candidate,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutCycleReadinessEvidence,
    StoredNewRolloutReadiness,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NEW_ROLLOUT_START_FALSE_FLAG_KEYS,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationStatus,
    new_rollout_start_authorization_action_fingerprint,
    new_rollout_start_authorization_fingerprint,
)


class NewRolloutStartAuthorizationContractError(RuntimeError):
    """Raised when P9M input or output violates the authorization boundary."""


_FALSE_ONLY_FIELDS = set(NEW_ROLLOUT_START_FALSE_FLAG_KEYS)


def assert_new_rollout_start_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise NewRolloutStartAuthorizationContractError("P9M_UNSAFE_PAYLOAD") from exc


def assert_new_rollout_start_authorization_action_safe(
    evidence: NewRolloutStartAuthorizationActionEvidence,
) -> None:
    try:
        validated = NewRolloutStartAuthorizationActionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_new_rollout_start_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except NewRolloutStartAuthorizationContractError:
        raise
    except Exception as exc:
        raise NewRolloutStartAuthorizationContractError("P9M_ACTION_UNSAFE") from exc
    if (
        new_rollout_start_authorization_action_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise NewRolloutStartAuthorizationContractError(
            "P9M_ACTION_FINGERPRINT_MISMATCH"
        )


def assert_new_rollout_start_authorization_safe(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> None:
    try:
        validated = NewRolloutStartAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_new_rollout_start_authorization_payload_safe(
            validated.model_dump(mode="json")
        )
    except NewRolloutStartAuthorizationContractError:
        raise
    except Exception as exc:
        raise NewRolloutStartAuthorizationContractError("P9M_EVIDENCE_UNSAFE") from exc
    if (
        new_rollout_start_authorization_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise NewRolloutStartAuthorizationContractError(
            "P9M_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if evidence.network_calls or any(
        getattr(evidence, key) for key in NEW_ROLLOUT_START_FALSE_FLAG_KEYS
    ):
        raise NewRolloutStartAuthorizationContractError("P9M_NO_APPLY_VIOLATION")


def assert_new_rollout_start_authorized(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> None:
    """Downstream guard: authorization only, never a P9M transition apply."""
    assert_new_rollout_start_authorization_safe(evidence)
    if (
        evidence.status
        is not NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    ):
        raise NewRolloutStartAuthorizationContractError("P9M_NOT_AUTHORIZED")
    if not evidence.readiness_verified:
        raise NewRolloutStartAuthorizationContractError("P9M_READINESS_NOT_VERIFIED")
    if not evidence.activation_binding_verified:
        raise NewRolloutStartAuthorizationContractError("P9M_BINDING_NOT_VERIFIED")
    if not evidence.lineage_verified:
        raise NewRolloutStartAuthorizationContractError("P9M_LINEAGE_NOT_VERIFIED")
    if evidence.approval_count < evidence.required_approvals:
        raise NewRolloutStartAuthorizationContractError("P9M_APPROVAL_QUORUM_MISSING")


def readiness_source_from_stored(
    stored: StoredNewRolloutReadiness,
) -> NewRolloutCycleReadinessEvidence:
    """Accept only a currently clean P9L readiness candidate as P9M source."""
    try:
        assert_new_rollout_ready_candidate(stored)
    except Exception as exc:
        raise NewRolloutStartAuthorizationContractError(
            "P9M_READINESS_NOT_READY"
        ) from exc
    return stored.evidence


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9M permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
