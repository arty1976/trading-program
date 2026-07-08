"""P9D no-execution and secret-safe confirm transition-apply contracts.

P9D is allowed to set ``transition_applied`` true -- it means the P8U journal
advanced ROLLBACK_REQUESTED -> ROLLED_BACK via the P8U machine. That flag is
therefore deliberately absent from the false-only set.

Everything else stays pinned false: ``rollback_executed`` (no system rollback is
ever performed), ``rollback_execution_allowed``, every ranking-replacement
permission, and every order / OMS / KIS flag.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_rollback_authorized,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
    ConfirmTransitionApplyStatus,
    confirm_transition_apply_fingerprint,
)


class CandidateConfirmTransitionContractError(RuntimeError):
    """Raised when P9D input or output violates a transition-apply boundary."""


# NOTE: ``transition_applied`` is intentionally NOT listed -- see module docstring.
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


def assert_confirm_transition_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateConfirmTransitionContractError("P9D_UNSAFE_PAYLOAD") from exc


def confirm_transition_authorization_from_document(
    document: dict[str, Any],
) -> ConfirmRollbackAuthorizationEvidence:
    """Parse and hard-verify a P9C authorization export as the P9D source."""
    try:
        evidence = ConfirmRollbackAuthorizationEvidence.model_validate(
            document.get("confirm_rollback_authorization", document)
        )
    except Exception as exc:
        raise CandidateConfirmTransitionContractError(
            "P9D_AUTHORIZATION_SOURCE_UNSAFE"
        ) from exc
    try:
        assert_confirm_rollback_authorized(evidence)
    except Exception as exc:
        raise CandidateConfirmTransitionContractError("P9D_NOT_AUTHORIZED") from exc
    return evidence


def assert_confirm_transition_apply_safe(
    evidence: ConfirmTransitionApplyEvidence,
) -> None:
    try:
        validated = ConfirmTransitionApplyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_confirm_transition_payload_safe(validated.model_dump(mode="json"))
    except CandidateConfirmTransitionContractError:
        raise
    except Exception as exc:
        raise CandidateConfirmTransitionContractError("P9D_EVIDENCE_UNSAFE") from exc
    if confirm_transition_apply_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateConfirmTransitionContractError("P9D_OUTPUT_FINGERPRINT_MISMATCH")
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
        raise CandidateConfirmTransitionContractError("P9D_NO_EXECUTION_VIOLATION")


def assert_confirm_transition_applied(
    evidence: ConfirmTransitionApplyEvidence,
) -> None:
    """Downstream guard: the P8U journal really did advance to ROLLED_BACK."""
    assert_confirm_transition_apply_safe(evidence)
    if evidence.status is not ConfirmTransitionApplyStatus.ROLLED_BACK_APPLIED:
        raise CandidateConfirmTransitionContractError("P9D_TRANSITION_NOT_APPLIED")
    if not evidence.transition_applied or evidence.applied_transition_id is None:
        raise CandidateConfirmTransitionContractError("P9D_TRANSITION_NOT_APPLIED")
    # The journal moved to ROLLED_BACK / NONE: the shadow dual-write experiment is
    # closed. Nothing was rolled back in the system, no ranking was replaced, and
    # no order / OMS / KIS path was touched.


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P9D permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
