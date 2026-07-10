from __future__ import annotations

from datetime import datetime

import pytest

from backend.portfolio.factor_candidate_reset_authorization_models import (
    RESET_FALSE_FLAG_KEYS,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_contracts import (
    ResetAuthorizationPersistenceContractError,
    assert_action_chain_valid,
    assert_activation_binding_valid,
    assert_activation_lineage_valid,
    assert_close_action_binding_valid,
    assert_p9e_close_carry_through_valid,
    assert_reset_authorization_bindings,
    assert_reset_authorization_persistable,
    assert_snapshot_consistent,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    ResetAuthorizationPersistenceStatus as Status,
    build_snapshot,
    is_reset_authorization_granted,
    reset_authorization_false_flags,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_reset_authorization_review_rules import (
    evaluate_reset_authorization_status,
)
from backend.tests.p9k_fixtures import (
    P9K_AFTER_TTL,
    P9K_NOW,
    authorized_context_p9k,
    ensure_stored_close,
    partial_context,
    pending_context,
    rejected_after_evidence_context,
    withdrawn_after_evidence_context,
)


pytestmark = pytest.mark.asyncio


async def test_p9h_gate_flags_are_pinned():
    assert "transition_applied" in RESET_FALSE_FLAG_KEYS
    assert "reset_applied" in RESET_FALSE_FLAG_KEYS
    assert "rollback_executed" in RESET_FALSE_FLAG_KEYS
    assert "kis_path_allowed" in RESET_FALSE_FLAG_KEYS
    assert len(RESET_FALSE_FLAG_KEYS) == 13


async def test_false_flags_all_false(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    flags = reset_authorization_false_flags(item.evidence)
    assert len(flags) == 13
    assert all(value is False for value in flags.values())


async def test_persistable_and_granted(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    assert_reset_authorization_persistable(item.evidence)
    assert is_reset_authorization_granted(item.evidence) is True


async def test_pending_and_partial_are_not_granted(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        pending = await pending_context(upstream, tmp_path / "pending")
        partial = await partial_context(upstream, tmp_path / "partial")
    assert is_reset_authorization_granted(pending.evidence) is False
    assert is_reset_authorization_granted(partial.evidence) is False


async def test_snapshot_prefix_is_the_shortest_match(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await withdrawn_after_evidence_context(upstream, tmp_path)
    assert len(item.actions) == 3
    assert snapshot_prefix_length(item.actions, item.evidence) == 2


async def test_snapshot_prefix_none_for_foreign_journal(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        authorized = await authorized_context_p9k(upstream, tmp_path / "a")
        partial = await partial_context(upstream, tmp_path / "b")
    assert snapshot_prefix_length(partial.actions, authorized.evidence) is None
    with pytest.raises(ResetAuthorizationPersistenceContractError) as exc:
        assert_snapshot_consistent(authorized.evidence, partial.actions)
    assert "SNAPSHOT_NOT_IN_JOURNAL" in str(exc.value)


async def test_build_snapshot_identifies_the_revoking_action(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await withdrawn_after_evidence_context(upstream, tmp_path)
    snapshot = build_snapshot(item.actions, 2)
    assert snapshot.total_action_count == 3
    assert snapshot.post_evidence_action_count == 1
    assert snapshot.revoked_after_evidence is True
    assert snapshot.revoking_action.value == "WITHDRAW"
    assert snapshot.revoking_operator_name == "carol"


async def test_bindings_validate(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    assert_action_chain_valid(item.actions)
    assert_close_action_binding_valid(item.evidence, item.actions)
    assert_activation_lineage_valid(item.activation_lineage)
    assert_activation_binding_valid(item.evidence, item.activation_lineage)
    assert (
        assert_reset_authorization_bindings(
            item.evidence, item.actions, item.activation_lineage
        )
        == 2
    )


async def test_action_close_binding_mismatch_detected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    foreign = item.evidence.model_construct(
        **{**item.evidence.model_dump(mode="python"), "close_fingerprint": "f" * 64}
    )
    with pytest.raises(ResetAuthorizationPersistenceContractError) as exc:
        assert_close_action_binding_valid(foreign, item.actions)
    assert "ACTION_CLOSE_BINDING_MISMATCH" in str(exc.value)


async def test_activation_binding_mismatch_detected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    truncated = item.activation_lineage[:-1]
    with pytest.raises(ResetAuthorizationPersistenceContractError) as exc:
        assert_activation_binding_valid(item.evidence, truncated)
    assert "BINDING_MISMATCH" in str(exc.value)


async def test_empty_activation_lineage_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        await authorized_context_p9k(upstream, tmp_path)
    with pytest.raises(ResetAuthorizationPersistenceContractError) as exc:
        assert_activation_lineage_valid([])
    assert "ACTIVATION_LINEAGE_EMPTY" in str(exc.value)


async def test_action_chain_rejects_action_after_terminal(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await withdrawn_after_evidence_context(upstream, tmp_path)
    reordered = [item.actions[2], item.actions[0]]
    with pytest.raises(ResetAuthorizationPersistenceContractError):
        assert_action_chain_valid(reordered)


async def test_empty_action_chain_is_legitimate():
    assert_action_chain_valid([])


async def test_p9e_close_carry_through_validates(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        stored_close = await ensure_stored_close(session, item)
        assert_p9e_close_carry_through_valid(item.evidence, stored_close)


async def test_p9e_close_carry_through_mismatch_detected(
    p9b_database, p9k_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    foreign = item.evidence.model_construct(
        **{**item.evidence.model_dump(mode="python"), "close_apply_id": "CTAE-" + "0" * 24}
    )
    async with p9k_database["factory"]() as session:
        stored_close = await ensure_stored_close(session, item)
        with pytest.raises(ResetAuthorizationPersistenceContractError) as exc:
            assert_p9e_close_carry_through_valid(foreign, stored_close)
    assert "CARRY_THROUGH_MISMATCH" in str(exc.value)


async def test_status_resolution_order(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        granted = await authorized_context_p9k(upstream, tmp_path / "granted")
        revoked = await withdrawn_after_evidence_context(upstream, tmp_path / "revoked")
        never = await rejected_after_evidence_context(upstream, tmp_path / "never")

    snapshot = build_snapshot(granted.actions, 2)
    assert (
        evaluate_reset_authorization_status(granted.evidence, snapshot, now=P9K_NOW)
        is Status.AUTHORIZATION_ACTIVE
    )
    assert (
        evaluate_reset_authorization_status(granted.evidence, snapshot, now=P9K_AFTER_TTL)
        is Status.AUTHORIZATION_EXPIRED
    )

    revoked_snapshot = build_snapshot(revoked.actions, 2)
    assert (
        evaluate_reset_authorization_status(
            revoked.evidence, revoked_snapshot, now=P9K_AFTER_TTL
        )
        is Status.AUTHORIZATION_REVOKED
    )

    never_snapshot = build_snapshot(never.actions, 1)
    assert (
        evaluate_reset_authorization_status(never.evidence, never_snapshot, now=P9K_NOW)
        is Status.AUTHORIZATION_NOT_GRANTED
    )


async def test_naive_now_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    snapshot = build_snapshot(item.actions, 2)
    with pytest.raises(ValueError):
        evaluate_reset_authorization_status(
            item.evidence, snapshot, now=datetime(2026, 7, 8, 17, 30)
        )
