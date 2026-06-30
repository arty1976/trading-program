from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_evidence_models import (
    KisVirtualOperatorReview,
    KisVirtualPortfolioStateEvidence,
    OperatorDecision,
    kis_virtual_operator_review_fingerprint,
    kis_virtual_state_evidence_fingerprint,
)
from backend.tests.p6i_fixtures import NOW


def _state_evidence_payload(**overrides):
    payload = {
        "smoke_result_id": "KVS-" + "a" * 24,
        "portfolio_snapshot_id": "PST-20260630-" + "b" * 12,
        "portfolio_output_fingerprint": "c" * 64,
        "status": "PASS",
        "as_of_date": "2026-06-30",
        "cash_weight": "0.40000000",
        "position_count": 1,
        "pending_order_count": 0,
        "state_reason_codes": ["PORTFOLIO_STATE_PASS"],
    }
    payload.update(overrides)
    return payload


def _build_state_evidence(**overrides):
    payload = _state_evidence_payload(**overrides)
    fp = kis_virtual_state_evidence_fingerprint(payload)
    return KisVirtualPortfolioStateEvidence(
        evidence_id="KVE-" + fp[:24], output_fingerprint=fp, **payload
    )


def _build_review(**overrides):
    payload = {
        "smoke_result_id": "KVS-" + "a" * 24,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "looks good",
        "reviewed_at": NOW.isoformat(),
    }
    payload.update(overrides)
    fp = kis_virtual_operator_review_fingerprint(payload)
    return KisVirtualOperatorReview(
        review_id="KVR-" + fp[:24],
        output_fingerprint=fp,
        smoke_result_id=payload["smoke_result_id"],
        operator_name=payload["operator_name"],
        decision=OperatorDecision(payload["decision"]),
        reason=payload["reason"],
        reviewed_at=NOW,
    )


def test_state_evidence_fingerprint_and_id_self_consistent():
    evidence = _build_state_evidence()
    assert evidence.evidence_id == "KVE-" + evidence.output_fingerprint[:24]
    assert kis_virtual_state_evidence_fingerprint(evidence) == evidence.output_fingerprint


def test_state_evidence_rejects_tamper():
    evidence = _build_state_evidence()
    payload = evidence.model_dump(mode="python")
    payload["position_count"] = 99
    with pytest.raises(ValidationError):
        KisVirtualPortfolioStateEvidence.model_validate(payload)


def test_review_fingerprint_and_id_self_consistent():
    review = _build_review()
    assert review.review_id == "KVR-" + review.output_fingerprint[:24]
    assert review.decision is OperatorDecision.APPROVED


def test_review_requires_operator_and_reason():
    with pytest.raises(ValidationError):
        _build_review(operator_name="")
    with pytest.raises(ValidationError):
        _build_review(reason="")


def test_review_requires_timezone_aware():
    payload = _build_review().model_dump(mode="python")
    payload["reviewed_at"] = payload["reviewed_at"].replace(tzinfo=None)
    with pytest.raises(ValidationError):
        KisVirtualOperatorReview.model_validate(payload)


def test_state_evidence_blocks_forbidden_field():
    # account_no / broker_order_id are rejected by the safety scanner via extra fields
    with pytest.raises(ValidationError):
        _build_state_evidence(account_no="123-45")
    with pytest.raises(ValidationError):
        _build_state_evidence(broker_order_id="ODNO-1")
