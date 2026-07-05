"""P8S fail-closed candidate canary execution persistence contracts.

These guards keep the P8R read-only execution evidence safe on the persistence
boundary: the source must revalidate, its output fingerprint must reproduce, and
its 19 no-submit permission flags must stay pinned. Reaching
``CANARY_REVIEW_CANDIDATE`` is an analysis outcome only -- it never grants order,
paper-order, OMS-draft, or candidate-ranking-replacement authority.
"""

from __future__ import annotations

from backend.portfolio.factor_candidate_canary_execution_contracts import (
    assert_candidate_canary_execution_safe,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
    candidate_canary_execution_fingerprint,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
    StoredCandidateCanaryExecution,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
    evaluate_canary_execution_status,
)


class CandidateCanaryExecutionPersistenceContractError(RuntimeError):
    """Raised when persisted P8S canary execution evidence is unsafe/inconsistent."""


def assert_candidate_canary_execution_persistable(
    evidence: CandidateScoringCanaryExecutionEvidence,
) -> None:
    try:
        assert_candidate_canary_execution_safe(evidence)
        validated = CandidateScoringCanaryExecutionEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise CandidateCanaryExecutionPersistenceContractError(
            "P8S_EXECUTION_EVIDENCE_UNSAFE"
        ) from exc
    if (
        candidate_canary_execution_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise CandidateCanaryExecutionPersistenceContractError(
            "P8S_EXECUTION_FINGERPRINT_MISMATCH"
        )


def evaluate_candidate_canary_execution_persistence_status(
    evidence: CandidateScoringCanaryExecutionEvidence,
    stored: StoredCandidateCanaryExecution,
    *,
    policy: CandidateCanaryExecutionReviewPolicy | None = None,
) -> CandidateCanaryExecutionPersistenceStatus:
    return evaluate_canary_execution_status(evidence, stored.reviews, policy=policy)


def assert_candidate_canary_execution_review_candidate(
    stored: StoredCandidateCanaryExecution,
    *,
    policy: CandidateCanaryExecutionReviewPolicy | None = None,
) -> None:
    assert_candidate_canary_execution_persistable(stored.evidence)
    status = evaluate_canary_execution_status(
        stored.evidence, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise CandidateCanaryExecutionPersistenceContractError(
            "P8S_LIFECYCLE_STATUS_MISMATCH"
        )
    if status is not CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE:
        raise CandidateCanaryExecutionPersistenceContractError(
            "P8S_DOWNSTREAM_NOT_READY"
        )
    # A review candidate is an analysis conclusion only: it never authorises
    # replacing the production P5C candidate ranking, and no P8S path applies it.
