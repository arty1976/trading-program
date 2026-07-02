from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskReview,
    PretradeRiskReviewDecision,
    pretrade_risk_from_storage_payload,
    pretrade_risk_review_fingerprint,
    pretrade_risk_storage_payload,
)
from backend.tests.p8f_fixtures import P8F_NOW, pass_evaluation


def test_storage_payload_round_trips_evidence():
    evidence = pass_evaluation()
    restored = pretrade_risk_from_storage_payload(
        pretrade_risk_storage_payload(evidence)
    )
    assert restored == evidence
    assert restored.output_fingerprint == evidence.output_fingerprint


def test_review_identifier_is_content_addressed():
    payload = {
        "evaluation_id": pass_evaluation().pretrade_risk_id,
        "operator_name": "alice",
        "decision": PretradeRiskReviewDecision.APPROVED,
        "reason": "pre-trade evaluation reviewed for execution",
        "reviewed_at": P8F_NOW,
    }
    review = PretradeRiskReview(
        review_id="PRER-" + pretrade_risk_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("PRER-")


def test_review_requires_timezone_aware_time():
    payload = {
        "evaluation_id": pass_evaluation().pretrade_risk_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 2),
    }
    with pytest.raises(ValidationError, match="timezone-aware"):
        PretradeRiskReview(
            review_id="PRER-" + pretrade_risk_review_fingerprint(payload)[:24],
            **payload,
        )
