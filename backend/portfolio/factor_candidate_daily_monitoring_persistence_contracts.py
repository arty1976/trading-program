"""P8Y fail-closed candidate daily monitoring persistence contracts.

These guards keep the P8X read-only monitoring summary safe on the persistence
boundary: the source must revalidate, its output fingerprint must reproduce, and
its 23 no-submit permission flags must stay pinned false. Reaching
``ROLLBACK_REVIEW_CANDIDATE`` is an analysis outcome only -- it proposes that an
operator run the P8U ``REQUEST_ROLLBACK`` action; no P8Y path executes a rollback
or replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_monitoring_safe,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
    daily_capture_monitoring_fingerprint,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceStatus,
    RankingRollbackReviewCandidate,
    StoredDailyMonitoringSummary,
    daily_monitoring_rollback_candidate_fingerprint,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
    evaluate_daily_monitoring_status,
)


class CandidateDailyMonitoringPersistenceContractError(RuntimeError):
    """Raised when persisted P8Y monitoring evidence is unsafe/inconsistent."""


def assert_daily_monitoring_persistable(
    summary: DailyCaptureMonitoringSummary,
) -> None:
    try:
        assert_daily_capture_monitoring_safe(summary)
        validated = DailyCaptureMonitoringSummary.model_validate(
            summary.model_dump(mode="python")
        )
    except Exception as exc:
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_SUMMARY_EVIDENCE_UNSAFE"
        ) from exc
    if daily_capture_monitoring_fingerprint(validated) != validated.output_fingerprint:
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_SUMMARY_FINGERPRINT_MISMATCH"
        )


def assert_rollback_candidate_safe(candidate: RankingRollbackReviewCandidate) -> None:
    try:
        validated = RankingRollbackReviewCandidate.model_validate(
            candidate.model_dump(mode="python")
        )
    except Exception as exc:
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_ROLLBACK_CANDIDATE_UNSAFE"
        ) from exc
    if (
        daily_monitoring_rollback_candidate_fingerprint(validated)
        != validated.output_fingerprint
    ):
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_ROLLBACK_CANDIDATE_FINGERPRINT_MISMATCH"
        )
    # A rollback candidate is a proposal only: it must never claim execution or
    # ranking-replacement authority.
    if (
        candidate.rollback_execution_allowed
        or candidate.ranking_replacement_allowed
        or candidate.candidate_selection_replacement_allowed
        or candidate.executed
    ):
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_ROLLBACK_EXECUTION_FORBIDDEN"
        )


def evaluate_candidate_daily_monitoring_persistence_status(
    summary: DailyCaptureMonitoringSummary,
    stored: StoredDailyMonitoringSummary,
    *,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> DailyMonitoringPersistenceStatus:
    return evaluate_daily_monitoring_status(summary, stored.reviews, policy=policy)


def assert_daily_monitoring_rollback_candidate(
    stored: StoredDailyMonitoringSummary,
    *,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> None:
    assert_daily_monitoring_persistable(stored.summary)
    status = evaluate_daily_monitoring_status(
        stored.summary, stored.reviews, policy=policy
    )
    if stored.evidence_status is not status:
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_LIFECYCLE_STATUS_MISMATCH"
        )
    if status is not DailyMonitoringPersistenceStatus.ROLLBACK_REVIEW_CANDIDATE:
        raise CandidateDailyMonitoringPersistenceContractError("P8Y_ROLLBACK_NOT_READY")
    if not stored.rollback_candidates:
        raise CandidateDailyMonitoringPersistenceContractError(
            "P8Y_ROLLBACK_CANDIDATE_MISSING"
        )
    for candidate in stored.rollback_candidates:
        assert_rollback_candidate_safe(candidate)
    # A rollback review candidate is an analysis conclusion only: it authorises
    # an operator to review the P8U REQUEST_ROLLBACK action, and no P8Y path
    # applies it or replaces the production P5C candidate ranking.
