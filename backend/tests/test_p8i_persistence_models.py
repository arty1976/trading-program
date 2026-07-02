from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.backtest.persistence_models import (
    WalkForwardReview,
    WalkForwardReviewDecision,
    backtest_result_from_storage_payload,
    backtest_result_storage_payload,
    walkforward_evidence_from_storage_payload,
    walkforward_evidence_storage_payload,
    walkforward_review_fingerprint,
)
from backend.tests.p8i_fixtures import P8I_NOW, backtest_result, robust_evidence


def test_backtest_result_storage_round_trips():
    result = backtest_result()
    restored = backtest_result_from_storage_payload(
        backtest_result_storage_payload(result)
    )
    assert restored == result


def test_walkforward_evidence_storage_round_trips():
    evidence = robust_evidence()
    restored = walkforward_evidence_from_storage_payload(
        walkforward_evidence_storage_payload(evidence)
    )
    assert restored == evidence
    assert restored.output_fingerprint == evidence.output_fingerprint


def test_review_identifier_is_content_addressed():
    payload = {
        "walkforward_id": robust_evidence().walkforward_id,
        "operator_name": "alice",
        "decision": WalkForwardReviewDecision.APPROVED,
        "reason": "robust across walk-forward windows",
        "reviewed_at": P8I_NOW,
    }
    review = WalkForwardReview(
        review_id="WFRR-" + walkforward_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("WFRR-")


def test_review_requires_timezone_aware_time():
    payload = {
        "walkforward_id": robust_evidence().walkforward_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 2),
    }
    with pytest.raises(ValidationError, match="timezone-aware"):
        WalkForwardReview(
            review_id="WFRR-" + walkforward_review_fingerprint(payload)[:24],
            **payload,
        )
