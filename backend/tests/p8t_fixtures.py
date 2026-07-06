"""P8T fixtures: P8S review-candidate source + P8R execution documents.

All builders are deterministic and database-free. They reuse the synthetic P8R
evidence builders from :mod:`backend.tests.p8s_execution_fixtures` (each already
internally fingerprint-consistent) and wrap them in the P8S persistence export
shape the P8T promotion gate consumes.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_export import (
    export_stored_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision,
    StoredCandidateCanaryExecution,
    candidate_canary_execution_review_fingerprint,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateConfig,
)
from backend.tests.p8s_execution_fixtures import (
    breached_evidence,
    legacy_only_evidence,
    not_ready_evidence,
    observed_evidence,
)


KST = ZoneInfo("Asia/Seoul")
P8T_NOW = datetime(2026, 7, 6, 10, 0, tzinfo=KST)
P8T_REVIEWED_AT = datetime(2026, 7, 5, 12, 0, tzinfo=KST)


def approved_review(
    evidence: CandidateScoringCanaryExecutionEvidence,
    *,
    operator: str = "risk-lead",
    reason: str = "approved for rollout gate",
    decision: CandidateCanaryExecutionReviewDecision = (
        CandidateCanaryExecutionReviewDecision.APPROVED
    ),
) -> CandidateCanaryExecutionReview:
    base = {
        "execution_id": evidence.execution_id,
        "operator_name": operator,
        "decision": decision.value,
        "reason": reason,
        "reviewed_at": P8T_REVIEWED_AT,
    }
    fingerprint = candidate_canary_execution_review_fingerprint(base)
    return CandidateCanaryExecutionReview(review_id="CCRR-" + fingerprint[:24], **base)


def stored_execution(
    evidence: CandidateScoringCanaryExecutionEvidence,
    *,
    reviews: list[CandidateCanaryExecutionReview] | None = None,
    status: CandidateCanaryExecutionPersistenceStatus = (
        CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE
    ),
) -> StoredCandidateCanaryExecution:
    return StoredCandidateCanaryExecution(
        evidence=evidence,
        reviews=reviews if reviews is not None else [approved_review(evidence)],
        evidence_status=status,
        persisted_at=P8T_NOW,
    )


def gate_config(
    evidence: CandidateScoringCanaryExecutionEvidence,
    review: CandidateCanaryExecutionReview,
    **updates,
) -> CandidateRankingRolloutGateConfig:
    payload = {
        "source_canary_review_id": review.review_id,
        "source_execution_id": evidence.execution_id,
        "expected_p8s_output_fingerprint": evidence.output_fingerprint,
        "expected_p8r_output_fingerprint": evidence.output_fingerprint,
        "expected_policy_fingerprint": evidence.policy_fingerprint,
        "expected_adoption_id": evidence.adoption_id,
        "min_approved_canary_days": evidence.observation_day_count,
    }
    payload.update(updates)
    return CandidateRankingRolloutGateConfig.model_validate(payload)


def rollout_context(
    *,
    evidence: CandidateScoringCanaryExecutionEvidence | None = None,
    reviews: list[CandidateCanaryExecutionReview] | None = None,
    status: CandidateCanaryExecutionPersistenceStatus = (
        CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE
    ),
    **config_updates,
) -> SimpleNamespace:
    evidence = evidence if evidence is not None else observed_evidence()
    review = (reviews[0] if reviews else None) or approved_review(evidence)
    review_list = reviews if reviews is not None else [review]
    stored = stored_execution(evidence, reviews=review_list, status=status)
    return SimpleNamespace(
        evidence=evidence,
        review=review,
        stored=stored,
        p8s_document=export_stored_candidate_canary_execution_json(stored),
        p8r_document=export_candidate_canary_execution_json(evidence),
        config=gate_config(evidence, review, **config_updates),
    )


__all__ = [
    "KST",
    "P8T_NOW",
    "P8T_REVIEWED_AT",
    "approved_review",
    "stored_execution",
    "gate_config",
    "rollout_context",
    "observed_evidence",
    "breached_evidence",
    "legacy_only_evidence",
    "not_ready_evidence",
]
