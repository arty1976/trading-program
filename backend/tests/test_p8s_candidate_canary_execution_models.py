from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_canary_execution_contracts import (
    assert_candidate_canary_execution_safe,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    KIS_CANDIDATE_CANARY_EXECUTION_PERSISTENCE_SCHEMA_VERSION,
    CandidateCanaryExecutionReview,
    CandidateCanaryExecutionReviewDecision,
    candidate_canary_execution_review_fingerprint,
    canary_execution_false_flags,
)
from backend.tests.p8s_execution_fixtures import (
    P8S_GENERATED_AT,
    observed_evidence,
)


_FALSE_FLAGS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "ranking_replacement_allowed",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
)


def test_observed_evidence_is_safe_and_id_bound():
    evidence = observed_evidence()
    assert_candidate_canary_execution_safe(evidence)
    assert evidence.execution_id == "CSCE-" + evidence.output_fingerprint[:24]
    assert evidence.observation_day_count == len(evidence.daily_observations)


def test_all_no_submit_flags_pinned_false():
    evidence = observed_evidence()
    flags = canary_execution_false_flags(evidence)
    assert set(flags) == set(_FALSE_FLAGS)
    assert all(value is False for value in flags.values())
    assert evidence.network_calls == 0


def test_tampered_fingerprint_rejected():
    evidence = observed_evidence()
    payload = evidence.model_dump(mode="python")
    payload["output_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError):
        CandidateScoringCanaryExecutionEvidence.model_validate(payload)


def test_review_id_must_match_fingerprint():
    evidence = observed_evidence()
    payload = {
        "execution_id": evidence.execution_id,
        "operator_name": "alice",
        "decision": CandidateCanaryExecutionReviewDecision.APPROVED.value,
        "reason": "ok",
        "reviewed_at": P8S_GENERATED_AT,
    }
    review_id = "CCRR-" + candidate_canary_execution_review_fingerprint(payload)[:24]
    review = CandidateCanaryExecutionReview(review_id=review_id, **payload)
    assert review.schema_version == KIS_CANDIDATE_CANARY_EXECUTION_PERSISTENCE_SCHEMA_VERSION
    with pytest.raises(ValidationError):
        CandidateCanaryExecutionReview(review_id="CCRR-" + "0" * 24, **payload)


def test_review_requires_timezone_aware():
    from datetime import datetime

    evidence = observed_evidence()
    payload = {
        "execution_id": evidence.execution_id,
        "operator_name": "alice",
        "decision": CandidateCanaryExecutionReviewDecision.REJECTED.value,
        "reason": "naive time",
        "reviewed_at": datetime(2026, 7, 5, 10, 0),
    }
    review_id = "CCRR-" + candidate_canary_execution_review_fingerprint(payload)[:24]
    with pytest.raises(ValidationError):
        CandidateCanaryExecutionReview(review_id=review_id, **payload)
