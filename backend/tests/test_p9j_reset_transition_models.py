from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_reset_transition_persistence_contracts import (
    ResetTransitionPersistenceContractError,
    assert_apply_binding_valid,
    assert_p9e_close_carry_through_valid,
    assert_reset_cycle_closed,
)
from backend.portfolio.factor_candidate_reset_transition_review_rules import (
    evaluate_reset_transition_status,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus as Status,
    ResetTransitionReview,
    ResetTransitionReviewDecision,
    reset_transition_review_fingerprint,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)
from backend.tests.p9j_fixtures import (
    P9J_NOW,
    applied_reset_context,
    blocked_reset_context,
    record_reset_apply,
)


pytestmark = pytest.mark.asyncio


async def test_applied_binding_accepts_reset_head_and_confirm_previous(
    p9j_database, tmp_path
):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)

    assert_apply_binding_valid(
        item.evidence, item.transition_lineage, item.authorization_lineage
    )
    assert item.transition_lineage[-1].action.value == "RESET"
    assert item.transition_lineage[-2].action.value == "CONFIRM_ROLLBACK"


async def test_binding_rejects_missing_reset_head(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
    with pytest.raises(ResetTransitionPersistenceContractError) as exc:
        assert_apply_binding_valid(
            item.evidence,
            item.transition_lineage[:-1],
            item.authorization_lineage,
        )
    assert "APPLIED_TRANSITION_BINDING" in str(exc.value)


async def test_p9e_close_must_be_rollback_chain_closed(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        assert_p9e_close_carry_through_valid(item.evidence, item.stored_close)


async def test_review_policy_statuses(p9j_database, tmp_path):
    applied_dir = tmp_path / "applied"
    blocked_dir = tmp_path / "blocked"
    applied_dir.mkdir()
    blocked_dir.mkdir()
    async with p9j_database["factory"]() as session:
        applied = await applied_reset_context(session, applied_dir)
        blocked = await blocked_reset_context(session, blocked_dir)

    assert evaluate_reset_transition_status(applied.evidence, []) is (
        Status.RESET_CYCLE_CLOSED
    )
    assert evaluate_reset_transition_status(blocked.evidence, []) is (
        Status.RESET_CLOSE_BLOCKED
    )
    payload = {
        "apply_id": applied.apply_id,
        "operator_name": "alice",
        "decision": ResetTransitionReviewDecision.DISPUTE.value,
        "reason": "contest reset close",
        "reviewed_at": P9J_NOW,
    }
    review = ResetTransitionReview(
        review_id="RSTR-" + reset_transition_review_fingerprint(payload)[:24],
        **payload,
    )
    assert evaluate_reset_transition_status(applied.evidence, [review]) is (
        Status.RESET_CLOSE_DISPUTED
    )


async def test_reset_cycle_closed_contract(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        stored = await ResetTransitionRepository(session).get_apply(item.apply_id)
    assert_reset_cycle_closed(stored)
