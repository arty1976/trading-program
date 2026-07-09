"""P9I no-execution and secret-safe RESET transition-apply contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    assert_reset_authorized,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyEvidence,
    ResetTransitionApplyStatus,
    reset_transition_apply_fingerprint,
)


class CandidateResetTransitionContractError(RuntimeError):
    """Raised when P9I input or output violates a transition-apply boundary."""


# ``transition_applied`` and ``reset_applied`` are intentionally absent: P9I is
# the phase that may append the P8U RESET transition. Everything that could imply
# rollback execution, ranking replacement, or order/OMS/KIS access remains false.
_FALSE_ONLY_FIELDS = {
    "rollback_executed",
    "rollback_execution_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "kis_path_allowed",
}


def assert_reset_transition_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateResetTransitionContractError("P9I_UNSAFE_PAYLOAD") from exc


def reset_transition_authorization_from_document(
    document: dict[str, Any],
) -> ResetAuthorizationEvidence:
    """Parse and hard-verify a P9H RESET authorization export as the P9I source."""
    try:
        evidence = ResetAuthorizationEvidence.model_validate(
            document.get("reset_authorization", document)
        )
    except Exception as exc:
        raise CandidateResetTransitionContractError(
            "P9I_AUTHORIZATION_SOURCE_UNSAFE"
        ) from exc
    try:
        assert_reset_authorized(evidence)
    except Exception as exc:
        raise CandidateResetTransitionContractError("P9I_NOT_AUTHORIZED") from exc
    return evidence


def assert_reset_transition_apply_safe(
    evidence: ResetTransitionApplyEvidence,
) -> None:
    try:
        validated = ResetTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_reset_transition_payload_safe(validated.model_dump(mode="json"))
    except CandidateResetTransitionContractError:
        raise
    except Exception as exc:
        raise CandidateResetTransitionContractError("P9I_EVIDENCE_UNSAFE") from exc
    if reset_transition_apply_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateResetTransitionContractError("P9I_OUTPUT_FINGERPRINT_MISMATCH")
    if any(
        (
            evidence.network_calls,
            evidence.rollback_executed,
            evidence.rollback_execution_allowed,
            evidence.ranking_application_allowed,
            evidence.ranking_replacement_allowed,
            evidence.candidate_selection_replacement_allowed,
            evidence.adopted_ranking_authoritative,
            evidence.target_weight_replacement_allowed,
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
            evidence.order_intent_allowed,
            evidence.paper_order_allowed,
            evidence.oms_draft_allowed,
        )
    ):
        raise CandidateResetTransitionContractError("P9I_NO_EXECUTION_VIOLATION")


def assert_reset_transition_applied(evidence: ResetTransitionApplyEvidence) -> None:
    """Downstream guard: the P8U journal really did advance to DISABLED."""
    assert_reset_transition_apply_safe(evidence)
    if evidence.status is not ResetTransitionApplyStatus.RESET_APPLIED:
        raise CandidateResetTransitionContractError("P9I_TRANSITION_NOT_APPLIED")
    if not evidence.transition_applied or not evidence.reset_applied:
        raise CandidateResetTransitionContractError("P9I_TRANSITION_NOT_APPLIED")
    if evidence.applied_transition_id is None:
        raise CandidateResetTransitionContractError("P9I_TRANSITION_NOT_APPLIED")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9I permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
