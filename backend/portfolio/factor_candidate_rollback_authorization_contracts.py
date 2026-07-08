"""P8Z no-execution and secret-safe rollback-authorization contracts.

An authorization is permission for an operator to run the P8U ``REQUEST_ROLLBACK``
action by hand. It is never permission for P8Z to run it. ``transition_applied``,
``rollback_executed``, ``rollback_execution_allowed`` and every ranking-replacement
permission must stay false everywhere in a P8Z payload.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationStatus,
    request_rollback_authorization_fingerprint,
    rollback_authorization_action_fingerprint,
)


class CandidateRollbackAuthorizationContractError(RuntimeError):
    """Raised when P8Z input or output violates an authorization boundary."""


_FALSE_ONLY_FIELDS = {
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "kis_path_allowed",
    "rollback_execution_allowed",
    "transition_applied",
    "rollback_executed",
}


def assert_rollback_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateRollbackAuthorizationContractError("P8Z_UNSAFE_PAYLOAD") from exc


def assert_rollback_authorization_action_safe(
    evidence: RollbackAuthorizationActionEvidence,
) -> None:
    try:
        validated = RollbackAuthorizationActionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_rollback_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateRollbackAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateRollbackAuthorizationContractError("P8Z_ACTION_UNSAFE") from exc
    if rollback_authorization_action_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateRollbackAuthorizationContractError(
            "P8Z_ACTION_FINGERPRINT_MISMATCH"
        )


def assert_request_rollback_authorization_safe(
    evidence: RequestRollbackAuthorizationEvidence,
) -> None:
    try:
        validated = RequestRollbackAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_rollback_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateRollbackAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateRollbackAuthorizationContractError("P8Z_EVIDENCE_UNSAFE") from exc
    if (
        request_rollback_authorization_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise CandidateRollbackAuthorizationContractError(
            "P8Z_OUTPUT_FINGERPRINT_MISMATCH"
        )
    if any(
        (
            evidence.network_calls,
            evidence.virtual_execution_allowed,
            evidence.order_submission_allowed,
            evidence.hashkey_allowed,
            evidence.signing_allowed,
            evidence.cash_order_allowed,
            evidence.oms_submit_allowed,
            evidence.submitted,
            evidence.order_endpoint_called,
            evidence.signing_endpoint_called,
            evidence.cash_order_endpoint_called,
            evidence.oms_submit_attempted,
            evidence.live_auto_enabled,
            evidence.kis_real_order_enabled,
            evidence.kis_path_allowed,
            evidence.ranking_application_allowed,
            evidence.ranking_replacement_allowed,
            evidence.candidate_selection_replacement_allowed,
            evidence.adopted_ranking_authoritative,
            evidence.target_weight_replacement_allowed,
            evidence.order_intent_allowed,
            evidence.paper_order_allowed,
            evidence.oms_draft_allowed,
            evidence.rollback_execution_allowed,
            evidence.transition_applied,
            evidence.rollback_executed,
        )
    ):
        raise CandidateRollbackAuthorizationContractError("P8Z_NO_EXECUTION_VIOLATION")


def assert_request_rollback_authorized(
    evidence: RequestRollbackAuthorizationEvidence,
) -> None:
    """Downstream guard: this evidence authorises a *manual* P8U REQUEST_ROLLBACK."""
    assert_request_rollback_authorization_safe(evidence)
    if evidence.status is not RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED:
        raise CandidateRollbackAuthorizationContractError("P8Z_NOT_AUTHORIZED")
    if not evidence.activation_binding_verified:
        raise CandidateRollbackAuthorizationContractError("P8Z_BINDING_NOT_VERIFIED")
    if evidence.approval_count < evidence.required_approval_count:
        raise CandidateRollbackAuthorizationContractError("P8Z_APPROVAL_QUORUM_MISSING")
    # Authorization is an operator permission, never an execution. No P8Z path
    # applies the P8U transition or replaces the production P5C ranking.


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8Z permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
