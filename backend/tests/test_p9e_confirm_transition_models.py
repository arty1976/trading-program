from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_confirm_transition_persistence_contracts import (
    ConfirmTransitionPersistenceContractError,
    assert_apply_binding_valid,
    assert_authorization_lineage_valid,
    assert_carry_through_complete,
    assert_transition_lineage_valid,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    CARRY_THROUGH_KEYS,
    ConfirmTransitionReview,
    ConfirmTransitionReviewDecision,
    _FALSE_FLAG_KEYS,
    confirm_transition_carry_through,
    confirm_transition_false_flags,
    confirm_transition_review_fingerprint,
)
from backend.tests.p9e_fixtures import P9E_NOW, blocked_context, closed_context


pytestmark = pytest.mark.asyncio


def _review(apply_id: str, decision: str, operator: str = "alice"):
    payload = {
        "apply_id": apply_id,
        "operator_name": operator,
        "decision": ConfirmTransitionReviewDecision(decision).value,
        "reason": "reviewed",
        "reviewed_at": P9E_NOW,
    }
    return ConfirmTransitionReview(
        review_id="CTRR-" + confirm_transition_review_fingerprint(payload)[:24], **payload
    )


async def test_carry_through_keys_cover_the_whole_chain():
    assert CARRY_THROUGH_KEYS == (
        "authorization_id",
        "confirm_candidate_id",
        "source_apply_id",
        "request_authorization_id",
        "monitoring_candidate_id",
        "summary_id",
    )


async def test_transition_applied_is_not_a_persisted_false_flag():
    """P9D may set transition_applied true, so P9E must not pin it false."""
    assert "transition_applied" not in _FALSE_FLAG_KEYS
    assert "rollback_executed" in _FALSE_FLAG_KEYS
    assert "candidate_selection_replacement_allowed" in _FALSE_FLAG_KEYS


async def test_false_flags_all_false_on_closed_evidence(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    flags = confirm_transition_false_flags(closed.evidence)
    assert len(flags) == 24
    assert all(value is False for value in flags.values())
    # ...even though the journal really did close.
    assert closed.evidence.transition_applied is True


async def test_carry_through_helper(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    chain = confirm_transition_carry_through(closed.evidence)
    assert set(chain) == set(CARRY_THROUGH_KEYS)
    assert_carry_through_complete(closed.evidence)


async def test_carry_through_incomplete_detected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    tampered = closed.evidence.model_construct(
        **{**closed.evidence.model_dump(mode="python"), "summary_id": "XXXX-" + "0" * 24}
    )
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_carry_through_complete(tampered)
    assert "CARRY_THROUGH_INCOMPLETE" in str(exc.value)


async def test_review_identifier_mismatch_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    review = _review(closed.apply_id, "ACK")
    data = review.model_dump(mode="python")
    data["reason"] = "tampered"
    with pytest.raises(ValueError):
        ConfirmTransitionReview.model_validate(data)


async def test_lineages_validate(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    assert_transition_lineage_valid(closed.transition_lineage)
    assert_authorization_lineage_valid(closed.authorization_lineage, closed.evidence)
    assert_apply_binding_valid(
        closed.evidence, closed.transition_lineage, closed.authorization_lineage
    )


async def test_transition_lineage_chain_break_detected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    broken = [closed.transition_lineage[0], closed.transition_lineage[2]]
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_transition_lineage_valid(broken)
    assert "CHAIN_BROKEN" in str(exc.value)


async def test_binding_rejects_wrong_head(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    truncated = closed.transition_lineage[:-1]  # head is ROLLBACK_REQUESTED
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_apply_binding_valid(closed.evidence, truncated, closed.authorization_lineage)
    assert "BINDING_MISMATCH" in str(exc.value)


async def test_empty_lineages_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_apply_binding_valid(closed.evidence, [], closed.authorization_lineage)
    assert "TRANSITION_LINEAGE_EMPTY" in str(exc.value)
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_authorization_lineage_valid([], closed.evidence)
    assert "AUTHORIZATION_LINEAGE_EMPTY" in str(exc.value)


async def test_authorization_lineage_candidate_binding_checked(p9b_database, tmp_path):
    """An authorization chain must bind this exact confirm candidate."""
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    foreign = closed.evidence.model_construct(
        **{
            **closed.evidence.model_dump(mode="python"),
            "candidate_fingerprint": "f" * 64,
        }
    )
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_authorization_lineage_valid(closed.authorization_lineage, foreign)
    assert "AUTHORIZATION_CANDIDATE_BINDING_MISMATCH" in str(exc.value)


async def test_authorization_lineage_must_be_authorized_when_applied(p9b_database, tmp_path):
    """A closed chain whose authorization journal never reached AUTHORIZED fails."""
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    single_approval = closed.authorization_lineage[:1]
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_authorization_lineage_valid(single_approval, closed.evidence)
    assert "NOT_AUTHORIZED" in str(exc.value)
