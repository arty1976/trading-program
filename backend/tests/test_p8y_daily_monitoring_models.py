from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_daily_capture_models import (
    TradingDayCaptureStatus,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringReview,
    RankingRollbackReviewCandidate,
    _FALSE_FLAG_KEYS,
    daily_monitoring_false_flags,
    daily_monitoring_from_storage_payload,
    daily_monitoring_incident_columns,
    daily_monitoring_storage_payload,
    incident_entries,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    build_rollback_review_candidate,
)
from backend.tests.p8y_fixtures import (
    P8Y_NOW,
    attention_summary,
    breach_summary,
    clear_summary,
    make_review,
)


def test_review_identifier_roundtrip():
    summary = breach_summary()
    review = make_review(summary.summary_id, "ESCALATE")
    assert review.review_id.startswith("DMRR-")
    assert len(review.review_id) == 29


def test_review_identifier_mismatch_rejected():
    summary = breach_summary()
    review = make_review(summary.summary_id, "ACK")
    data = review.model_dump(mode="python")
    data["reason"] = "tampered"  # keep the stale review_id
    with pytest.raises(ValueError):
        DailyMonitoringReview.model_validate(data)


def test_false_flags_all_pinned_false():
    summary = clear_summary()
    flags = daily_monitoring_false_flags(summary)
    assert len(flags) == 23
    assert set(flags) == set(_FALSE_FLAG_KEYS)
    assert all(value is False for value in flags.values())


def test_incident_entries_only_attention_statuses():
    summary = attention_summary()
    incidents = incident_entries(summary)
    types = {entry.status for entry in incidents}
    assert types == {TradingDayCaptureStatus.FAILED, TradingDayCaptureStatus.MISSING}
    # The clean captured day is not an incident.
    assert all(entry.status is not TradingDayCaptureStatus.CAPTURED for entry in incidents)


def test_incident_columns_have_fingerprint():
    summary = breach_summary()
    incident = incident_entries(summary)[0]
    columns = daily_monitoring_incident_columns(incident)
    assert columns["incident_type"] == "BREACH_FLAGGED"
    assert len(columns["incident_fingerprint"]) == 64
    assert columns["entry_fingerprint"] == incident.entry_fingerprint


def test_storage_payload_roundtrip():
    summary = attention_summary()
    payload = daily_monitoring_storage_payload(summary)
    restored = daily_monitoring_from_storage_payload(payload)
    assert restored == summary


def test_rollback_candidate_binds_p8u_transition():
    summary = breach_summary()
    review = make_review(summary.summary_id, "ESCALATE", now=P8Y_NOW)
    candidate = build_rollback_review_candidate(summary, review, now=P8Y_NOW)
    assert candidate is not None
    assert candidate.candidate_id.startswith("DMRC-")
    assert candidate.proposed_action == "REQUEST_ROLLBACK"
    assert candidate.from_state == "SHADOW_ACTIVE"
    assert candidate.to_state == "ROLLBACK_REQUESTED"
    assert candidate.activation_transition_id == summary.activation_transition_id
    assert candidate.adoption_id == summary.adoption_id
    assert candidate.escalation_review_id == review.review_id
    # A candidate never claims execution or replacement authority.
    assert candidate.rollback_execution_allowed is False
    assert candidate.ranking_replacement_allowed is False
    assert candidate.executed is False


def test_rollback_candidate_fingerprint_tamper_rejected():
    summary = breach_summary()
    review = make_review(summary.summary_id, "ESCALATE")
    candidate = build_rollback_review_candidate(summary, review, now=P8Y_NOW)
    assert candidate is not None
    data = candidate.model_dump(mode="python")
    data["operator_name"] = "someone-else"  # keep the stale candidate_id/fingerprint
    with pytest.raises(ValueError):
        RankingRollbackReviewCandidate.model_validate(data)
