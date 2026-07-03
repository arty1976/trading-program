from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowReview,
    CandidateShadowRolloutPolicy,
    CandidateShadowRolloutStatus,
    candidate_shadow_review_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    evaluate_candidate_shadow_rollout,
)
from backend.tests.p8o_fixtures import P8O_NOW, permissive_policy, shadow_evidence


def _approved(validation_id: str) -> CandidateShadowReview:
    payload = {
        "shadow_validation_id": validation_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "criteria reviewed",
        "reviewed_at": P8O_NOW,
    }
    return CandidateShadowReview(
        review_id="CSRR-" + candidate_shadow_review_fingerprint(payload)[:24],
        **payload,
    )


@pytest.mark.asyncio
async def test_policy_pass_plus_approval_is_rollout_review_candidate(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
    status, reasons = evaluate_candidate_shadow_rollout(
        evidence, [_approved(evidence.validation_id)], permissive_policy()
    )
    assert status is CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE
    assert "P8O_ROLLOUT_CRITERIA_PASSED" in reasons


@pytest.mark.asyncio
async def test_policy_threshold_failure_is_rollout_blocked(p8o_database):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session)
    status, reasons = evaluate_candidate_shadow_rollout(
        evidence, [_approved(evidence.validation_id)], CandidateShadowRolloutPolicy()
    )
    assert status is CandidateShadowRolloutStatus.ROLLOUT_BLOCKED
    assert any("RANK_DELTA" in reason or "TOP_N" in reason for reason in reasons)


@pytest.mark.asyncio
async def test_missing_sector_data_blocks_unless_policy_explicitly_allows_it(
    p8o_database,
):
    async with p8o_database["factory"]() as session:
        evidence = await shadow_evidence(session, with_sectors=False)
    review = _approved(evidence.validation_id)
    blocked, reasons = evaluate_candidate_shadow_rollout(
        evidence, [review], permissive_policy()
    )
    allowed, _ = evaluate_candidate_shadow_rollout(
        evidence,
        [review],
        permissive_policy(allow_sector_shift_without_sector_data=True),
    )
    assert blocked is CandidateShadowRolloutStatus.ROLLOUT_BLOCKED
    assert "P8O_SECTOR_DATA_REQUIRED" in reasons
    assert allowed is CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE
