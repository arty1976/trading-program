"""P8Y review-policy judgment for persisted P8X monitoring summaries.

The policy classifies a persisted monitoring summary into one of seven statuses
and decides whether an operator ESCALATE turns into a P8U ``REQUEST_ROLLBACK``
review candidate. Reaching ``ROLLBACK_REVIEW_CANDIDATE`` is an analysis outcome
only: it proposes that an operator run the P8U rollback action but never applies
it, and it never replaces the production P5C candidate ranking.

Status mapping from the P8X ``monitoring_status`` plus operator reviews:

* run_mode PLAN                       -> ``MONITORING_PLANNED``
* ``MONITORING_OK``                   -> ``MONITORING_CLEAR`` (reviews do not change it)
* ``MONITORING_BREACH_FLAGGED``       -> ``MONITORING_BREACH`` (base, unreviewed)
* ``MONITORING_ATTENTION``            -> ``MONITORING_ATTENTION`` (base, unreviewed)
* any ESCALATE + rollback-eligible    -> ``ROLLBACK_REVIEW_CANDIDATE``
* any ESCALATE, not rollback-eligible -> ``ACKNOWLEDGED``
* any DISMISS (no overriding ESCALATE)-> ``DISMISSED``
* any ACK                             -> ``ACKNOWLEDGED``
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringStatus,
    DailyCaptureMonitoringSummary,
    DailyCaptureRunMode,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceStatus,
    DailyMonitoringReview,
    DailyMonitoringReviewDecision,
    RankingRollbackReviewCandidate,
    _ROLLBACK_TRIGGER_STATUSES,
    daily_monitoring_rollback_candidate_fingerprint,
)


class DailyMonitoringReviewPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # An ESCALATE is a safety-critical signal. When both an ESCALATE and a
    # DISMISS exist, keep the window escalated unless this is disabled.
    escalate_overrides_dismiss: bool = True
    # A rollback candidate can only reference P8U when the summary is bound to a
    # shadow-active activation transition with an adoption.
    require_activation_binding_for_rollback: bool = True


def default_daily_monitoring_review_policy() -> DailyMonitoringReviewPolicy:
    return DailyMonitoringReviewPolicy()


_BASE_STATUS = {
    DailyCaptureMonitoringStatus.MONITORING_OK: (
        DailyMonitoringPersistenceStatus.MONITORING_CLEAR
    ),
    DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED: (
        DailyMonitoringPersistenceStatus.MONITORING_BREACH
    ),
    DailyCaptureMonitoringStatus.MONITORING_ATTENTION: (
        DailyMonitoringPersistenceStatus.MONITORING_ATTENTION
    ),
}


def is_rollback_eligible(
    summary: DailyCaptureMonitoringSummary,
    *,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> bool:
    """Whether an ESCALATE on this summary can bind a P8U rollback proposal."""
    if policy is None:
        policy = default_daily_monitoring_review_policy()
    if summary.run_mode is not DailyCaptureRunMode.EXECUTE:
        return False
    if summary.monitoring_status not in _ROLLBACK_TRIGGER_STATUSES:
        return False
    if not policy.require_activation_binding_for_rollback:
        return summary.shadow_active
    return (
        summary.shadow_active
        and summary.activation_transition_id is not None
        and summary.adoption_id is not None
    )


def evaluate_daily_monitoring_status(
    summary: DailyCaptureMonitoringSummary,
    reviews: list[DailyMonitoringReview],
    *,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> DailyMonitoringPersistenceStatus:
    if policy is None:
        policy = default_daily_monitoring_review_policy()

    if summary.run_mode is DailyCaptureRunMode.PLAN:
        return DailyMonitoringPersistenceStatus.MONITORING_PLANNED

    base = _BASE_STATUS[summary.monitoring_status]

    # A clean window is informational; reviews do not reclassify it.
    if base is DailyMonitoringPersistenceStatus.MONITORING_CLEAR:
        return base

    has_escalate = any(
        r.decision is DailyMonitoringReviewDecision.ESCALATE for r in reviews
    )
    has_dismiss = any(
        r.decision is DailyMonitoringReviewDecision.DISMISS for r in reviews
    )
    has_ack = any(r.decision is DailyMonitoringReviewDecision.ACK for r in reviews)

    if has_escalate and (not has_dismiss or policy.escalate_overrides_dismiss):
        if is_rollback_eligible(summary, policy=policy):
            return DailyMonitoringPersistenceStatus.ROLLBACK_REVIEW_CANDIDATE
        # Escalation recorded but there is no shadow-active binding to roll back.
        return DailyMonitoringPersistenceStatus.ACKNOWLEDGED

    if has_dismiss:
        return DailyMonitoringPersistenceStatus.DISMISSED

    if has_ack:
        return DailyMonitoringPersistenceStatus.ACKNOWLEDGED

    return base


def build_rollback_review_candidate(
    summary: DailyCaptureMonitoringSummary,
    review: DailyMonitoringReview,
    *,
    now,
    policy: DailyMonitoringReviewPolicy | None = None,
) -> RankingRollbackReviewCandidate | None:
    """Build the P8U ``REQUEST_ROLLBACK`` proposal an ESCALATE raises.

    Returns ``None`` when the escalation is not a rollback trigger or the summary
    lacks a shadow-active activation/adoption binding. The candidate is a
    proposal only: it never runs the rollback and never replaces the ranking.
    """
    if policy is None:
        policy = default_daily_monitoring_review_policy()
    if review.decision is not DailyMonitoringReviewDecision.ESCALATE:
        return None
    if not is_rollback_eligible(summary, policy=policy):
        return None

    draft = RankingRollbackReviewCandidate.model_construct(
        candidate_id="DMRC-" + "0" * 24,
        summary_id=summary.summary_id,
        activation_transition_id=summary.activation_transition_id,
        adoption_id=summary.adoption_id,
        source_gate_id=summary.source_gate_id,
        escalation_review_id=review.review_id,
        operator_name=review.operator_name,
        trigger_monitoring_status=summary.monitoring_status,
        breach_count=summary.breach_count,
        missing_count=summary.missing_count,
        failed_count=summary.failed_count,
        shadow_inactive_count=summary.shadow_inactive_count,
        reason_codes=sorted(summary.reason_codes),
        generated_at=now,
        output_fingerprint="0" * 64,
    )
    fingerprint = daily_monitoring_rollback_candidate_fingerprint(draft)
    data = draft.model_dump(mode="python")
    data["candidate_id"] = "DMRC-" + fingerprint[:24]
    data["output_fingerprint"] = fingerprint
    return RankingRollbackReviewCandidate.model_validate(data)
