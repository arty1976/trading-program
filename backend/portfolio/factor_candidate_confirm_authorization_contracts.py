"""P9C no-execution and secret-safe confirm-authorization contracts.

An authorization is permission for an operator to run the P8U ``CONFIRM_ROLLBACK``
action by hand. It is never permission for P9C to run it. ``transition_applied``,
``rollback_executed``, ``rollback_execution_allowed`` and every ranking-replacement
permission must stay false everywhere in a P9C payload.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationStatus,
    ConfirmRollbackAuthorizationEvidence,
    confirm_authorization_action_fingerprint,
    confirm_rollback_authorization_fingerprint,
)


class CandidateConfirmAuthorizationContractError(RuntimeError):
    """Raised when P9C input or output violates an authorization boundary."""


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
    "executed",
}


def assert_confirm_authorization_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateConfirmAuthorizationContractError("P9C_UNSAFE_PAYLOAD") from exc


def assert_confirm_authorization_action_safe(
    evidence: ConfirmAuthorizationActionEvidence,
) -> None:
    try:
        validated = ConfirmAuthorizationActionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_confirm_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateConfirmAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateConfirmAuthorizationContractError("P9C_ACTION_UNSAFE") from exc
    if confirm_authorization_action_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateConfirmAuthorizationContractError(
            "P9C_ACTION_FINGERPRINT_MISMATCH"
        )


def assert_confirm_rollback_authorization_safe(
    evidence: ConfirmRollbackAuthorizationEvidence,
) -> None:
    try:
        validated = ConfirmRollbackAuthorizationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_confirm_authorization_payload_safe(validated.model_dump(mode="json"))
    except CandidateConfirmAuthorizationContractError:
        raise
    except Exception as exc:
        raise CandidateConfirmAuthorizationContractError("P9C_EVIDENCE_UNSAFE") from exc
    if (
        confirm_rollback_authorization_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise CandidateConfirmAuthorizationContractError(
            "P9C_OUTPUT_FINGERPRINT_MISMATCH"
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
        raise CandidateConfirmAuthorizationContractError("P9C_NO_EXECUTION_VIOLATION")


def assert_confirm_rollback_authorized(
    evidence: ConfirmRollbackAuthorizationEvidence,
) -> None:
    """Downstream guard: this evidence authorises a *manual* P8U CONFIRM_ROLLBACK."""
    assert_confirm_rollback_authorization_safe(evidence)
    if evidence.status is not ConfirmAuthorizationStatus.CONFIRM_ROLLBACK_AUTHORIZED:
        raise CandidateConfirmAuthorizationContractError("P9C_NOT_AUTHORIZED")
    if not evidence.activation_binding_verified:
        raise CandidateConfirmAuthorizationContractError("P9C_BINDING_NOT_VERIFIED")
    if evidence.approval_count < evidence.required_approval_count:
        raise CandidateConfirmAuthorizationContractError("P9C_APPROVAL_QUORUM_MISSING")
    # Authorization is an operator permission, never an execution. No P9C path
    # applies the P8U transition or executes a system rollback.


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9C permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
