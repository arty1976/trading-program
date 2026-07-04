"""P8R source, replay, and no-submit execution-evidence contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
    assert_candidate_scoring_canary_safe,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
    candidate_canary_execution_fingerprint,
)
from backend.portfolio.factor_candidate_canary_models import CandidateScoringCanaryPlanEvidence


class CandidateCanaryExecutionContractError(RuntimeError):
    """Raised when P8R input or output violates read-only canary boundaries."""


def canary_execution_plan_from_document(document: dict[str, Any]) -> CandidateScoringCanaryPlanEvidence:
    try:
        assert_candidate_scoring_canary_payload_safe(document)
        plan = CandidateScoringCanaryPlanEvidence.model_validate(
            document.get("candidate_scoring_canary_plan", document)
        )
        assert_candidate_scoring_canary_safe(plan)
        return plan
    except Exception as exc:
        raise CandidateCanaryExecutionContractError("P8R_SOURCE_PLAN_UNSAFE") from exc


def assert_candidate_canary_execution_safe(evidence: CandidateScoringCanaryExecutionEvidence) -> None:
    try:
        validated = CandidateScoringCanaryExecutionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_candidate_scoring_canary_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise CandidateCanaryExecutionContractError("P8R_EXECUTION_UNSAFE") from exc
    if candidate_canary_execution_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateCanaryExecutionContractError("P8R_OUTPUT_FINGERPRINT_MISMATCH")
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
        raise CandidateCanaryExecutionContractError("P8R_NO_SUBMIT_VIOLATION")
