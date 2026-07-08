from __future__ import annotations

from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
    build_rollback_review_candidate,
    evaluate_daily_monitoring_status,
    is_rollback_eligible,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    attention_summary,
    breach_summary,
    clear_summary,
    make_review,
    planned_summary,
    unbound_breach_summary,
)


def test_planned_summary_is_monitoring_planned():
    assert (
        evaluate_daily_monitoring_status(planned_summary(), [])
        is Status.MONITORING_PLANNED
    )


def test_clear_summary_ignores_reviews():
    summary = clear_summary()
    reviews = [make_review(summary.summary_id, "ACK")]
    assert (
        evaluate_daily_monitoring_status(summary, reviews) is Status.MONITORING_CLEAR
    )


def test_unreviewed_breach_and_attention_base_status():
    assert (
        evaluate_daily_monitoring_status(breach_summary(), [])
        is Status.MONITORING_BREACH
    )
    assert (
        evaluate_daily_monitoring_status(attention_summary(), [])
        is Status.MONITORING_ATTENTION
    )


def test_ack_and_dismiss_transitions():
    summary = breach_summary()
    assert (
        evaluate_daily_monitoring_status(summary, [make_review(summary.summary_id, "ACK")])
        is Status.ACKNOWLEDGED
    )
    assert (
        evaluate_daily_monitoring_status(
            summary, [make_review(summary.summary_id, "DISMISS")]
        )
        is Status.DISMISSED
    )


def test_escalate_eligible_becomes_rollback_candidate():
    summary = breach_summary()
    reviews = [make_review(summary.summary_id, "ESCALATE")]
    assert (
        evaluate_daily_monitoring_status(summary, reviews)
        is Status.ROLLBACK_REVIEW_CANDIDATE
    )


def test_escalate_without_binding_is_acknowledged():
    summary = unbound_breach_summary()
    reviews = [make_review(summary.summary_id, "ESCALATE")]
    assert not is_rollback_eligible(summary)
    assert evaluate_daily_monitoring_status(summary, reviews) is Status.ACKNOWLEDGED


def test_escalate_overrides_dismiss_by_default():
    summary = breach_summary()
    reviews = [
        make_review(summary.summary_id, "DISMISS", operator_name="a"),
        make_review(summary.summary_id, "ESCALATE", operator_name="b"),
    ]
    assert (
        evaluate_daily_monitoring_status(summary, reviews)
        is Status.ROLLBACK_REVIEW_CANDIDATE
    )


def test_dismiss_wins_when_override_disabled():
    summary = breach_summary()
    policy = DailyMonitoringReviewPolicy(escalate_overrides_dismiss=False)
    reviews = [
        make_review(summary.summary_id, "DISMISS", operator_name="a"),
        make_review(summary.summary_id, "ESCALATE", operator_name="b"),
    ]
    assert (
        evaluate_daily_monitoring_status(summary, reviews, policy=policy)
        is Status.DISMISSED
    )


def test_builder_returns_none_for_non_escalate():
    summary = breach_summary()
    review = make_review(summary.summary_id, "ACK")
    assert build_rollback_review_candidate(summary, review, now=P8Y_NOW) is None


def test_builder_returns_none_for_clear_window():
    summary = clear_summary()
    review = make_review(summary.summary_id, "ESCALATE")
    assert build_rollback_review_candidate(summary, review, now=P8Y_NOW) is None
