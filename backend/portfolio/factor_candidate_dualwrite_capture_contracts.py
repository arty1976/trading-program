"""P8W no-replacement and secret-safe capture contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
    candidate_dualwrite_capture_fingerprint,
)


class CandidateDualwriteCaptureContractError(RuntimeError):
    """Raised when P8W input or output violates a capture boundary."""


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
}


def assert_dualwrite_capture_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateDualwriteCaptureContractError("P8W_UNSAFE_PAYLOAD") from exc


def assert_dualwrite_capture_safe(
    evidence: CandidateDualwriteCaptureEvidence,
) -> None:
    try:
        validated = CandidateDualwriteCaptureEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_dualwrite_capture_payload_safe(validated.model_dump(mode="json"))
    except CandidateDualwriteCaptureContractError:
        raise
    except Exception as exc:
        raise CandidateDualwriteCaptureContractError("P8W_EVIDENCE_UNSAFE") from exc
    if candidate_dualwrite_capture_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateDualwriteCaptureContractError("P8W_OUTPUT_FINGERPRINT_MISMATCH")
    if evidence.legacy_selection_unchanged is not True:
        raise CandidateDualwriteCaptureContractError("P8W_LEGACY_SELECTION_MUTATED")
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
        )
    ):
        raise CandidateDualwriteCaptureContractError("P8W_NO_SUBMIT_VIOLATION")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8W permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
