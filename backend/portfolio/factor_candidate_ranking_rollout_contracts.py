"""P8T source-parsing, no-submit, and secret-safe promotion-gate contracts."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
    assert_candidate_scoring_canary_safe,
)
from backend.portfolio.factor_candidate_canary_execution_contracts import (
    assert_candidate_canary_execution_safe,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
)
from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanEvidence,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
    candidate_ranking_rollout_fingerprint,
)


class CandidateRankingRolloutContractError(RuntimeError):
    """Raised when P8T input or output violates a promotion-gate boundary."""


# The P8T gate never authorises ranking application or any downstream submit
# path. Every one of these permission fields must remain false everywhere in a
# payload, including inside embedded P8S/P8R/P8Q source documents.
_FALSE_ONLY_FIELDS = {
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "kis_path_allowed",
    "rollback_execution_allowed",
}


class RankingRolloutP8SSource(BaseModel):
    """Parsed P8S persistence-review source consumed by the P8T gate."""

    model_config = {"frozen": True, "arbitrary_types_allowed": True}

    evidence: CandidateScoringCanaryExecutionEvidence
    evidence_status: CandidateCanaryExecutionPersistenceStatus
    review_ids: tuple[str, ...]
    approved: bool
    rejected: bool


def assert_ranking_rollout_payload_safe(value: Any) -> None:
    try:
        assert_candidate_scoring_canary_payload_safe(value)
        _assert_permissions_false(value)
    except Exception as exc:
        raise CandidateRankingRolloutContractError("P8T_UNSAFE_PAYLOAD") from exc


def ranking_rollout_p8s_source_from_document(
    document: dict[str, Any],
) -> RankingRolloutP8SSource:
    try:
        assert_ranking_rollout_payload_safe(document)
        evidence_payload = document.get(
            "candidate_scoring_canary_execution", document
        )
        evidence = CandidateScoringCanaryExecutionEvidence.model_validate(
            evidence_payload
        )
        assert_candidate_canary_execution_safe(evidence)
        persistence = document.get("candidate_canary_execution_persistence")
        if not isinstance(persistence, dict):
            raise ValueError("P8T_P8S_PERSISTENCE_BLOCK_MISSING")
        status = CandidateCanaryExecutionPersistenceStatus(
            persistence["evidence_status"]
        )
        reviews = persistence.get("reviews") or []
        review_ids = tuple(str(item["review_id"]) for item in reviews)
        decisions = {str(item.get("decision")) for item in reviews}
        return RankingRolloutP8SSource(
            evidence=evidence,
            evidence_status=status,
            review_ids=review_ids,
            approved="APPROVED" in decisions,
            rejected="REJECTED" in decisions,
        )
    except CandidateRankingRolloutContractError:
        raise
    except Exception as exc:
        raise CandidateRankingRolloutContractError("P8T_P8S_SOURCE_UNSAFE") from exc


def ranking_rollout_p8r_execution_from_document(
    document: dict[str, Any],
) -> CandidateScoringCanaryExecutionEvidence:
    try:
        assert_ranking_rollout_payload_safe(document)
        evidence = CandidateScoringCanaryExecutionEvidence.model_validate(
            document.get("candidate_scoring_canary_execution", document)
        )
        assert_candidate_canary_execution_safe(evidence)
        return evidence
    except CandidateRankingRolloutContractError:
        raise
    except Exception as exc:
        raise CandidateRankingRolloutContractError("P8T_P8R_SOURCE_UNSAFE") from exc


def ranking_rollout_p8q_plan_from_document(
    document: dict[str, Any],
) -> CandidateScoringCanaryPlanEvidence:
    try:
        assert_ranking_rollout_payload_safe(document)
        plan = CandidateScoringCanaryPlanEvidence.model_validate(
            document.get("candidate_scoring_canary_plan", document)
        )
        assert_candidate_scoring_canary_safe(plan)
        return plan
    except CandidateRankingRolloutContractError:
        raise
    except Exception as exc:
        raise CandidateRankingRolloutContractError("P8T_P8Q_SOURCE_UNSAFE") from exc


def assert_ranking_rollout_gate_safe(
    evidence: CandidateRankingRolloutGateEvidence,
) -> None:
    try:
        validated = CandidateRankingRolloutGateEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_ranking_rollout_payload_safe(validated.model_dump(mode="json"))
    except CandidateRankingRolloutContractError:
        raise
    except Exception as exc:
        raise CandidateRankingRolloutContractError("P8T_EVIDENCE_UNSAFE") from exc
    if candidate_ranking_rollout_fingerprint(evidence) != evidence.output_fingerprint:
        raise CandidateRankingRolloutContractError("P8T_OUTPUT_FINGERPRINT_MISMATCH")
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
            evidence.ranking_application_allowed,
            evidence.ranking_replacement_allowed,
            evidence.target_weight_replacement_allowed,
            evidence.order_intent_allowed,
            evidence.paper_order_allowed,
            evidence.oms_draft_allowed,
            evidence.rollback_execution_allowed,
        )
    ):
        raise CandidateRankingRolloutContractError("P8T_NO_SUBMIT_VIOLATION")


def assert_ranking_rollout_gate_ready(
    evidence: CandidateRankingRolloutGateEvidence,
) -> None:
    from backend.portfolio.factor_candidate_ranking_rollout_models import (
        CandidateRankingRolloutStatus,
    )

    assert_ranking_rollout_gate_safe(evidence)
    if evidence.status is not CandidateRankingRolloutStatus.RANKING_ROLLOUT_READY_CANDIDATE:
        raise CandidateRankingRolloutContractError("P8T_RANKING_ROLLOUT_NOT_READY")


def _assert_permissions_false(value: Any) -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS and nested is not False:
                raise ValueError(f"P8T permission must be false: {key}")
            _assert_permissions_false(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_permissions_false(item)
