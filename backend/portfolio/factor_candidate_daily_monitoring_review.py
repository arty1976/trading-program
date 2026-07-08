"""P8Y operator review lifecycle for persisted P8X monitoring summaries.

Submitting a review records an append-only ACK / ESCALATE / DISMISS decision; an
ESCALATE on a shadow-active, activation-bound breach/attention window also stores
a P8U ``REQUEST_ROLLBACK`` review candidate. The summary reports the derived
persistence status. No path grants order, paper-order, OMS-draft, rollback
execution, or candidate-ranking-replacement authority: ``ranking_replacement_blocked``
is always ``True`` and ``rollback_executed`` is always ``False``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringReview,
    DailyMonitoringReviewDecision,
    StoredDailyMonitoringSummary,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
    evaluate_daily_monitoring_status,
)


class CandidateDailyMonitoringReviewError(RuntimeError):
    """Raised for P8Y review lifecycle violations."""


async def submit_daily_monitoring_review(
    session: AsyncSession,
    summary_id: str,
    *,
    operator_name: str,
    decision: str,
    reason: str,
    now: datetime,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> DailyMonitoringReview:
    repository = CandidateDailyMonitoringRepository(session)
    review = await repository.record_review(
        summary_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
        policy=policy,
    )
    await session.flush()
    return review


def summarize_daily_monitoring(
    stored: StoredDailyMonitoringSummary,
    *,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> dict:
    status = evaluate_daily_monitoring_status(
        stored.summary, stored.reviews, policy=policy
    )
    summary = stored.summary
    return {
        "summary_id": summary.summary_id,
        "monitoring_status": summary.monitoring_status.value,
        "evidence_status": status.value,
        "run_mode": summary.run_mode.value,
        "shadow_active": summary.shadow_active,
        "review_count": len(stored.reviews),
        "acknowledged": any(
            r.decision is DailyMonitoringReviewDecision.ACK for r in stored.reviews
        ),
        "escalated": any(
            r.decision is DailyMonitoringReviewDecision.ESCALATE for r in stored.reviews
        ),
        "dismissed": any(
            r.decision is DailyMonitoringReviewDecision.DISMISS for r in stored.reviews
        ),
        "expected_day_count": summary.expected_day_count,
        "breach_count": summary.breach_count,
        "missing_count": summary.missing_count,
        "failed_count": summary.failed_count,
        "shadow_inactive_count": summary.shadow_inactive_count,
        "rollback_candidate_count": len(stored.rollback_candidates),
        "ranking_replacement_blocked": True,
        "rollback_executed": False,
    }
