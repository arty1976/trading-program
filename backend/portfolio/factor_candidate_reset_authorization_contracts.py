"""P9H no-execution and secret-safe reset-authorization contracts.

An authorization is permission for an operator to run the P8U ``RESET`` action by
hand. It is never permission for P9H to run it. ``transition_applied``,
``reset_applied``, ``rollback_executed``, ``rollback_execution_allowed`` and every
ranking-replacement / order / OMS / KIS / broker permission must stay false
everywhere in a P9H payload.

``reset_source_from_stored`` is the input boundary: it accepts a P9E stored close
evidence only when its status is ``ROLLBACK_CHAIN_CLOSED`` and the P9E close
contract holds (replay parity, lineage, carry-through). Anything else --
``CLOSE_BLOCKED``, ``CLOSE_DISPUTED``, missing apply, stale lineage -- is rejected.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_contracts import (
    assert_rollback_chain_closed,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
    StoredConfirmTransitionApply,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    RESET_FALSE_FLAG_KEYS,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationStatus,
    reset_authorization_action_fingerprint,
    reset_authorization_fingerprint,
)


class CandidateResetAuthorizationContractError(RuntimeError):
    """Raised when P9H input or output violates an authorization boundary."""


_FALSE_ONLY_FIELDS = set(RESET_FALSE_FLAG_KEYS)


def assert_reset_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateResetAuthorizationContractError("P9H_UNSAFE_PAYLOAD") from exc


def assert_reset_authorization_action_safe(
    evidence: ResetAuthorizationActionEvidence,
) -> None:
    try:
        validated = ResetAuthorizationActionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_reset_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateResetAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateResetAuthorizationContractError("P9H_ACTION_UNSAFE") from exc
    if reset_authorization_action_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateResetAuthorizationContractError("P9H_ACTION_FINGERPRINT_MISMATCH")


def assert_reset_authorization_safe(evidence: ResetAuthorizationEvidence) -> None:
    try:
        validated = ResetAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_reset_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateResetAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateResetAuthorizationContractError("P9H_EVIDENCE_UNSAFE") from exc
    if reset_authorization_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateResetAuthorizationContractError("P9H_OUTPUT_FINGERPRINT_MISMATCH")
    if evidence.network_calls or any(
        getattr(evidence, key) for key in RESET_FALSE_FLAG_KEYS
    ):
        raise CandidateResetAuthorizationContractError("P9H_NO_EXECUTION_VIOLATION")


def assert_reset_authorized(evidence: ResetAuthorizationEvidence) -> None:
    """Downstream guard: this evidence authorises a *manual* P8U RESET."""
    assert_reset_authorization_safe(evidence)
    if evidence.status is not ResetAuthorizationStatus.RESET_AUTHORIZED:
        raise CandidateResetAuthorizationContractError("P9H_NOT_AUTHORIZED")
    if not evidence.activation_binding_verified:
        raise CandidateResetAuthorizationContractError("P9H_BINDING_NOT_VERIFIED")
    if not evidence.chain_close_verified:
        raise CandidateResetAuthorizationContractError("P9H_CHAIN_NOT_CLOSED")
    if evidence.approval_count < evidence.required_approvals:
        raise CandidateResetAuthorizationContractError("P9H_APPROVAL_QUORUM_MISSING")
    # Authorization is an operator permission, never an execution. No P9H path
    # applies the P8U RESET transition or replaces the production P5C ranking.


def reset_source_from_stored(
    stored: StoredConfirmTransitionApply,
    *,
    policy=None,
) -> ConfirmTransitionApplyEvidence:
    """Accept a P9E close evidence only when the rollback chain is cleanly closed."""
    if (
        stored.evidence_status
        is not ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED
    ):
        raise CandidateResetAuthorizationContractError("P9H_CHAIN_NOT_CLOSED")
    try:
        assert_rollback_chain_closed(stored, policy=policy)
    except Exception as exc:
        raise CandidateResetAuthorizationContractError("P9H_CLOSE_EVIDENCE_UNSAFE") from exc
    return stored.evidence


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9H permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
