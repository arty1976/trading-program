from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NEW_ROLLOUT_START_FALSE_FLAG_KEYS,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_contracts import (
    NewRolloutStartAuthorizationPersistenceContractError,
    assert_action_chain_valid,
    assert_authorization_time_activation_valid,
    assert_new_rollout_start_authorization_bindings,
    assert_new_rollout_start_authorization_persistable,
    assert_snapshot_consistent,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationPersistenceStatus as Status,
    build_snapshot,
    is_new_rollout_start_authorization_granted,
    new_rollout_start_authorization_false_flags,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_review_rules import (
    evaluate_new_rollout_start_authorization_status,
)
from backend.tests.p9p_fixtures import (
    P9P_AFTER_TTL,
    P9P_NOW,
    authorized_context_p9p,
    partial_context_p9p,
    pending_context_p9p,
    rejected_after_evidence_context_p9p,
    withdrawn_after_evidence_context_p9p,
)


pytestmark = pytest.mark.asyncio


async def test_p9m_gate_flags_are_pinned_for_p9p():
    assert "transition_applied" in NEW_ROLLOUT_START_FALSE_FLAG_KEYS
    assert "arm_dry_run_applied" in NEW_ROLLOUT_START_FALSE_FLAG_KEYS
    assert "dry_run_armed" in NEW_ROLLOUT_START_FALSE_FLAG_KEYS
    assert "kis_path_allowed" in NEW_ROLLOUT_START_FALSE_FLAG_KEYS


async def test_false_flags_all_false(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    flags = new_rollout_start_authorization_false_flags(item.evidence)
    assert flags["transition_applied"] is False
    assert flags["arm_dry_run_applied"] is False
    assert flags["dry_run_armed"] is False
    assert flags["order_submission_allowed"] is False
    assert all(value is False for value in flags.values())


async def test_persistable_and_granted(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    assert_new_rollout_start_authorization_persistable(item.evidence)
    assert is_new_rollout_start_authorization_granted(item.evidence) is True


async def test_pending_and_partial_are_not_granted(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        pending = await pending_context_p9p(session, tmp_path / "pending")
        partial = await partial_context_p9p(session, tmp_path / "partial")
    assert is_new_rollout_start_authorization_granted(pending.evidence) is False
    assert is_new_rollout_start_authorization_granted(partial.evidence) is False


async def test_snapshot_prefix_is_the_shortest_match(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
    assert len(item.actions) == 3
    assert snapshot_prefix_length(item.actions, item.evidence) == 2
    snapshot = build_snapshot(item.actions, 2)
    assert snapshot.snapshot_prefix_length == 2
    assert snapshot.total_action_count == 3
    assert snapshot.revoked_after_evidence is True
    assert snapshot.revoking_action_type.value == "WITHDRAW"


async def test_snapshot_prefix_none_for_foreign_journal(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        authorized = await authorized_context_p9p(session, tmp_path / "a")
        partial = await partial_context_p9p(session, tmp_path / "b")
    assert snapshot_prefix_length(partial.actions, authorized.evidence) is None
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError) as exc:
        assert_snapshot_consistent(authorized.evidence, partial.actions)
    assert "SNAPSHOT_PREFIX_NOT_FOUND" in str(exc.value)


async def test_bindings_validate(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    assert_action_chain_valid(item.actions)
    assert_authorization_time_activation_valid(item.evidence, item.activation_lineage)
    assert (
        assert_new_rollout_start_authorization_bindings(
            item.evidence, item.actions, item.activation_lineage
        )
        == 2
    )


async def test_action_chain_rejects_sequence_gap(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    broken = item.actions[1].model_copy(update={"sequence_index": 3})
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError) as exc:
        assert_action_chain_valid([item.actions[0], broken])
    assert "ACTION_SEQUENCE_MISMATCH" in str(exc.value) or "ACTION_CHAIN_UNSAFE" in str(
        exc.value
    )


async def test_action_chain_rejects_duplicate_approver(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    duplicate = item.actions[1].model_copy(
        update={"operator_action": item.actions[0].operator_action}
    )
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError) as exc:
        assert_action_chain_valid([item.actions[0], duplicate])
    assert "DUPLICATE_APPROVER" in str(exc.value) or "ACTION_CHAIN_UNSAFE" in str(
        exc.value
    )


async def test_action_chain_rejects_action_after_terminal(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError):
        assert_action_chain_valid(item.actions + [item.actions[-1]])


async def test_activation_wrong_reset_head_fails_closed(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    truncated = item.activation_lineage[:-1]
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError) as exc:
        assert_authorization_time_activation_valid(item.evidence, truncated)
    assert "RESET_HEAD_MISMATCH" in str(exc.value)


async def test_status_resolution_order(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        granted = await authorized_context_p9p(session, tmp_path / "granted")
        revoked = await withdrawn_after_evidence_context_p9p(session, tmp_path / "revoked")
        never = await rejected_after_evidence_context_p9p(session, tmp_path / "never")
    assert (
        evaluate_new_rollout_start_authorization_status(
            granted.evidence, build_snapshot(granted.actions, 2), now=P9P_NOW
        )
        is Status.AUTHORIZATION_ACTIVE
    )
    assert (
        evaluate_new_rollout_start_authorization_status(
            granted.evidence, build_snapshot(granted.actions, 2), now=P9P_AFTER_TTL
        )
        is Status.AUTHORIZATION_EXPIRED
    )
    assert (
        evaluate_new_rollout_start_authorization_status(
            revoked.evidence, build_snapshot(revoked.actions, 2), now=P9P_NOW
        )
        is Status.AUTHORIZATION_REVOKED
    )
    assert (
        evaluate_new_rollout_start_authorization_status(
            never.evidence, build_snapshot(never.actions, 1), now=P9P_NOW
        )
        is Status.AUTHORIZATION_NOT_GRANTED
    )


async def test_naive_now_rejected(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
    with pytest.raises(ValueError):
        evaluate_new_rollout_start_authorization_status(
            item.evidence,
            build_snapshot(item.actions, 2),
            now=datetime(2026, 7, 9, 2, 0),
        )
