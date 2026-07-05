from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as Status,
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision as Decision,
    candidate_canary_execution_review_fingerprint,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
    evaluate_canary_execution_status,
)
from backend.tests.p8s_execution_fixtures import (
    breached_evidence,
    legacy_only_evidence,
    not_ready_evidence,
    observed_evidence,
)


KST = ZoneInfo("Asia/Seoul")


def _review(evidence, decision: Decision) -> CandidateCanaryExecutionReview:
    payload = {
        "execution_id": evidence.execution_id,
        "operator_name": "operator",
        "decision": decision.value,
        "reason": "review",
        "reviewed_at": datetime(2026, 7, 5, 10, 0, tzinfo=KST),
    }
    review_id = "CCRR-" + candidate_canary_execution_review_fingerprint(payload)[:24]
    return CandidateCanaryExecutionReview(review_id=review_id, **payload)


def test_observed_without_review_is_not_ready():
    assert (
        evaluate_canary_execution_status(observed_evidence(), [])
        is Status.NOT_READY
    )


def test_observed_with_approval_is_review_candidate():
    evidence = observed_evidence()
    status = evaluate_canary_execution_status(
        evidence, [_review(evidence, Decision.APPROVED)]
    )
    assert status is Status.CANARY_REVIEW_CANDIDATE


def test_rejection_overrides_to_fail():
    evidence = observed_evidence()
    status = evaluate_canary_execution_status(
        evidence,
        [_review(evidence, Decision.APPROVED), _review(evidence, Decision.REJECTED)],
    )
    assert status is Status.FAIL


def test_legacy_only_is_review_only():
    assert (
        evaluate_canary_execution_status(legacy_only_evidence(), [])
        is Status.REVIEW_ONLY
    )


def test_breach_detected_is_blocked():
    evidence = breached_evidence()
    status = evaluate_canary_execution_status(
        evidence, [_review(evidence, Decision.APPROVED)]
    )
    assert status is Status.CANARY_BLOCKED


def test_not_ready_source_is_not_ready():
    assert (
        evaluate_canary_execution_status(not_ready_evidence(), [])
        is Status.NOT_READY
    )


def test_insufficient_days_blocks_review_candidate():
    evidence = observed_evidence()
    strict = CandidateCanaryExecutionReviewPolicy(min_observation_days=99)
    status = evaluate_canary_execution_status(
        evidence, [_review(evidence, Decision.APPROVED)], policy=strict
    )
    assert status is Status.CANARY_BLOCKED


def test_drift_ceiling_blocks_review_candidate():
    evidence = observed_evidence()
    strict = CandidateCanaryExecutionReviewPolicy(
        max_allowed_worst_top_n_drift_ratio=Decimal("0.01")
    )
    status = evaluate_canary_execution_status(
        evidence, [_review(evidence, Decision.APPROVED)], policy=strict
    )
    assert status is Status.CANARY_BLOCKED


def test_no_operator_review_required_promotes_without_approval():
    evidence = observed_evidence()
    relaxed = CandidateCanaryExecutionReviewPolicy(require_operator_review=False)
    status = evaluate_canary_execution_status(evidence, [], policy=relaxed)
    assert status is Status.CANARY_REVIEW_CANDIDATE
