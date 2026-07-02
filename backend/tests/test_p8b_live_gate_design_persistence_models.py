from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LIVE_GATE_DESIGN_CONTRACT_FIELDS,
    LiveGateDesignReview,
    LiveGateDesignReviewDecision,
    live_gate_design_contract_fingerprints,
    live_gate_design_review_fingerprint,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8b_fixtures import ready_design


def test_contract_fingerprints_cover_all_eight_contracts():
    fingerprints = live_gate_design_contract_fingerprints(ready_design())
    assert tuple(fingerprints) == LIVE_GATE_DESIGN_CONTRACT_FIELDS
    assert all(len(value) == 64 for value in fingerprints.values())


def test_review_identifier_is_content_addressed():
    payload = {
        "design_id": ready_design().design_id,
        "operator_name": "alice",
        "decision": LiveGateDesignReviewDecision.APPROVED,
        "reason": "implementation contract reviewed",
        "reviewed_at": P7I_NOW,
    }
    review = LiveGateDesignReview(
        review_id="VGDR-" + live_gate_design_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("VGDR-")


def test_review_requires_timezone_aware_time():
    payload = {
        "design_id": ready_design().design_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 2),
    }
    with pytest.raises(ValidationError, match="timezone-aware"):
        LiveGateDesignReview(
            review_id="VGDR-" + live_gate_design_review_fingerprint(payload)[:24],
            **payload,
        )
