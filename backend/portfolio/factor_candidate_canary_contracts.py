"""P8Q source replay, no-submit, and secret-safe contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
    CandidateScoringCanaryStatus,
    candidate_scoring_canary_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    assert_candidate_shadow_multiday_payload_safe,
    assert_candidate_shadow_multiday_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
)


class CandidateScoringCanaryContractError(RuntimeError):
    """Raised when P8Q input or output violates a design-only boundary."""


_FALSE_ONLY_FIELDS = {
    "ranking_replacement_allowed",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "kis_path_allowed",
    "rollback_execution_allowed",
}


def assert_candidate_scoring_canary_payload_safe(value: Any) -> None:
    try:
        assert_candidate_shadow_multiday_payload_safe(value)
        _assert_p8q_permissions_false(value)
    except Exception as exc:
        raise CandidateScoringCanaryContractError("P8Q_UNSAFE_PAYLOAD") from exc


def candidate_shadow_multiday_from_document(
    document: dict[str, Any],
) -> CandidateShadowMultidayEvidence:
    try:
        assert_candidate_scoring_canary_payload_safe(document)
        payload = document.get("candidate_shadow_multiday_aggregation", document)
        source = CandidateShadowMultidayEvidence.model_validate(payload)
        assert_candidate_shadow_multiday_safe(source)
        return source
    except Exception as exc:
        raise CandidateScoringCanaryContractError("P8Q_SOURCE_EVIDENCE_UNSAFE") from exc


def assert_candidate_scoring_canary_safe(
    evidence: CandidateScoringCanaryPlanEvidence,
) -> None:
    try:
        validated = CandidateScoringCanaryPlanEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_candidate_scoring_canary_payload_safe(validated.model_dump(mode="json"))
    except CandidateScoringCanaryContractError:
        raise
    except Exception as exc:
        raise CandidateScoringCanaryContractError("P8Q_EVIDENCE_UNSAFE") from exc
    if candidate_scoring_canary_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateScoringCanaryContractError("P8Q_OUTPUT_FINGERPRINT_MISMATCH")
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
            evidence.ranking_replacement_allowed,
            evidence.target_weight_replacement_allowed,
            evidence.order_intent_allowed,
            evidence.paper_order_allowed,
            evidence.oms_draft_allowed,
        )
    ):
        raise CandidateScoringCanaryContractError("P8Q_NO_SUBMIT_VIOLATION")


def assert_candidate_scoring_canary_ready(
    evidence: CandidateScoringCanaryPlanEvidence,
) -> None:
    assert_candidate_scoring_canary_safe(evidence)
    if evidence.status is not CandidateScoringCanaryStatus.CANARY_PLAN_READY:
        raise CandidateScoringCanaryContractError("P8Q_CANARY_PLAN_NOT_READY")


def _assert_p8q_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8Q permission must be false: {key}")
            _assert_p8q_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_p8q_permissions_false(item)
