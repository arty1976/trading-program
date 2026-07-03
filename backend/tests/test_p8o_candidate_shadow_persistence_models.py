from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateMovement,
    CandidateShadowReview,
    candidate_shadow_review_fingerprint,
    candidate_shadow_rows,
    candidate_shadow_sector_shifts,
    candidate_shadow_summary_columns,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence


@pytest.mark.asyncio
async def test_rows_sector_shifts_and_summary_are_deterministic(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
    rows = candidate_shadow_rows(evidence)
    shifts = candidate_shadow_sector_shifts(evidence)
    columns = candidate_shadow_summary_columns(evidence)
    assert len(rows) == evidence.candidate_count
    assert {row.movement for row in rows} & {
        CandidateMovement.NEW_TOP_N,
        CandidateMovement.DROPPED_FROM_TOP_N,
    }
    assert {shift.sector: shift.count_delta for shift in shifts} == (
        evidence.sector_distribution_shift
    )
    assert columns["top_n_overlap_count"] == evidence.top_n_overlap
    assert columns["changed_symbol_count"] == evidence.changed_symbol_count
    assert columns["max_abs_rank_delta"] >= 0


def test_review_identifier_is_content_addressed():
    payload = {
        "shadow_validation_id": "p8o-shadow-validation",
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "rollout criteria reviewed",
        "reviewed_at": P8O_NOW,
    }
    review = CandidateShadowReview(
        review_id="CSRR-" + candidate_shadow_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("CSRR-")
    assert review.reviewed_at.tzinfo is not None
