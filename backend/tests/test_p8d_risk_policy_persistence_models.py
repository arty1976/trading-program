from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_risk_policy_models import (
    RISK_POLICY_REQUIRED_CHECK_FIELDS,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyReview,
    RiskPolicyReviewDecision,
    risk_policy_check_rows,
    risk_policy_from_storage_payload,
    risk_policy_review_fingerprint,
    risk_policy_storage_payload,
)
from backend.tests.p8d_fixtures import P8D_NOW, ready_policy_evidence


def test_check_rows_cover_all_required_checks():
    rows = risk_policy_check_rows(ready_policy_evidence().policy)
    assert sorted(row.check_name for row in rows) == sorted(
        RISK_POLICY_REQUIRED_CHECK_FIELDS
    )
    assert all(row.required for row in rows)
    assert all(row.enabled for row in rows)
    assert all(len(row.check_fingerprint) == 64 for row in rows)


def test_storage_payload_round_trips_evidence():
    evidence = ready_policy_evidence()
    restored = risk_policy_from_storage_payload(
        risk_policy_storage_payload(evidence)
    )
    assert restored == evidence
    assert restored.output_fingerprint == evidence.output_fingerprint


def test_review_identifier_is_content_addressed():
    payload = {
        "policy_id": ready_policy_evidence().risk_policy_id,
        "operator_name": "alice",
        "decision": RiskPolicyReviewDecision.APPROVED,
        "reason": "risk policy reviewed for activation",
        "reviewed_at": P8D_NOW,
    }
    review = RiskPolicyReview(
        review_id="VRPR-" + risk_policy_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("VRPR-")


def test_review_requires_timezone_aware_time():
    payload = {
        "policy_id": ready_policy_evidence().risk_policy_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 2),
    }
    with pytest.raises(ValidationError, match="timezone-aware"):
        RiskPolicyReview(
            review_id="VRPR-" + risk_policy_review_fingerprint(payload)[:24],
            **payload,
        )
