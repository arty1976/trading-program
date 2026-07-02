from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_pretrade_risk_models import (
    CandidateOrderDraft,
    candidate_order_draft_fingerprint,
    kis_virtual_pretrade_risk_fingerprint,
)
from backend.tests.p8e_fixtures import candidate_draft, evaluate


def test_candidate_draft_fingerprint_is_content_addressed():
    draft = candidate_draft()
    assert draft.draft_fingerprint == candidate_order_draft_fingerprint(draft)
    assert draft.submitted is False


def test_candidate_draft_rejects_notional_mismatch():
    payload = candidate_draft().model_dump(mode="python")
    payload["notional_krw"] = payload["notional_krw"] + 1
    with pytest.raises(ValidationError, match="notional_krw must equal"):
        CandidateOrderDraft.model_validate(payload)


def test_candidate_draft_rejects_submitted_true():
    payload = candidate_draft().model_dump(mode="python")
    payload["submitted"] = True
    with pytest.raises(ValidationError):
        CandidateOrderDraft.model_validate(payload)


def test_candidate_draft_forbids_broker_identifier():
    payload = candidate_draft().model_dump(mode="python")
    payload["broker_order_id"] = "X123"
    with pytest.raises(ValidationError):
        CandidateOrderDraft.model_validate(payload)


def test_evidence_fingerprint_is_deterministic():
    first = evaluate()
    second = evaluate()
    assert first.output_fingerprint == second.output_fingerprint
    assert first.pretrade_risk_id == second.pretrade_risk_id
    assert first.output_fingerprint == kis_virtual_pretrade_risk_fingerprint(first)
