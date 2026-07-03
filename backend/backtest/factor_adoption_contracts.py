"""P8L fail-closed factor-comparison persistence and adoption contracts."""

from __future__ import annotations

from backend.backtest.factor_adoption_models import (
    FactorComparisonPersistenceStatus,
    FactorComparisonReview,
    FactorComparisonReviewDecision,
    StoredFactorComparison,
)
from backend.backtest.factor_comparison_models import (
    ComparisonStatus,
    FactorScoringComparisonEvidence,
    assert_factor_comparison_safe,
    factor_comparison_evidence_fingerprint,
)
from backend.backtest.factor_scoring import factor_scoring_policy_fingerprint


class FactorAdoptionContractError(RuntimeError):
    """Raised when P8L evidence or lifecycle state is unsafe."""


def assert_comparison_persistable(evidence: FactorScoringComparisonEvidence) -> None:
    try:
        assert_factor_comparison_safe(evidence)
        validated = FactorScoringComparisonEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
    except Exception as exc:
        raise FactorAdoptionContractError("P8L_COMPARISON_UNSAFE") from exc
    if factor_comparison_evidence_fingerprint(validated) != validated.output_fingerprint:
        raise FactorAdoptionContractError("P8L_COMPARISON_FINGERPRINT_MISMATCH")
    if (
        factor_scoring_policy_fingerprint(validated.improved_policy)
        != validated.improved_policy_fingerprint
    ):
        raise FactorAdoptionContractError("P8L_POLICY_FINGERPRINT_MISMATCH")


def evaluate_comparison_persistence_status(
    evidence: FactorScoringComparisonEvidence,
    reviews: list[FactorComparisonReview],
) -> FactorComparisonPersistenceStatus:
    if evidence.status in (ComparisonStatus.NOT_IMPROVED, ComparisonStatus.FAIL) or any(
        review.decision is FactorComparisonReviewDecision.REJECTED
        for review in reviews
    ):
        return FactorComparisonPersistenceStatus.FAIL
    if evidence.status is ComparisonStatus.IMPROVED and any(
        review.decision is FactorComparisonReviewDecision.APPROVED
        for review in reviews
    ):
        return FactorComparisonPersistenceStatus.ADOPTION_CANDIDATE
    return FactorComparisonPersistenceStatus.NOT_READY


def assert_adoption_ready(stored: StoredFactorComparison) -> None:
    assert_comparison_persistable(stored.evidence)
    expected = evaluate_comparison_persistence_status(stored.evidence, stored.reviews)
    if stored.comparison_status is not expected:
        raise FactorAdoptionContractError("P8L_LIFECYCLE_STATUS_MISMATCH")
    if expected is not FactorComparisonPersistenceStatus.ADOPTION_CANDIDATE:
        raise FactorAdoptionContractError("P8L_NOT_ADOPTION_CANDIDATE")


assert_factor_adoption_ready = assert_adoption_ready
