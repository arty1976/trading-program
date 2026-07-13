from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    NewRolloutStartAuthorizationManifestError,
    append_new_rollout_start_authorization_action,
    derive_new_rollout_start_authorization_state,
    read_new_rollout_start_authorization_journal,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationLifecycle,
    new_rollout_start_authorization_action_fingerprint,
)
from backend.tests.p9m_fixtures import (
    P9M_NOW,
    authorization_context,
    authorize_start,
    record_action,
)


pytestmark = pytest.mark.asyncio


async def test_empty_journal_is_pending(tmp_path):
    state = replay_new_rollout_start_authorization_journal(tmp_path / "missing.jsonl")
    assert state.lifecycle is NewRolloutStartAuthorizationLifecycle.PENDING
    assert state.action_count == 0
    assert state.rollout_started is False
    assert state.arm_dry_run_applied is False


async def test_append_and_replay_hash_chain(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    first = record_action(ctx, "APPROVE", operator_name="alice")
    second = record_action(ctx, "APPROVE", operator_name="bob")
    actions = read_new_rollout_start_authorization_journal(ctx.journal_path)
    state = derive_new_rollout_start_authorization_state(actions)
    assert [item.action_id for item in actions] == [first.action_id, second.action_id]
    assert second.previous_action_id == first.action_id
    assert state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
    assert state.approver_names == ["alice", "bob"]


async def test_append_is_idempotent_for_same_action(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    action = record_action(ctx, "APPROVE", operator_name="alice")
    append_new_rollout_start_authorization_action(ctx.journal_path, action)
    assert len(read_new_rollout_start_authorization_journal(ctx.journal_path)) == 1


async def test_duplicate_approver_rejected_by_chain(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    with pytest.raises(Exception) as exc:
        record_action(ctx, "APPROVE", operator_name="alice")
    assert "DUPLICATE_APPROVER" in str(exc.value)


async def test_journal_readiness_binding_mismatch_rejected(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            first = await authorization_context(upstream, session, tmp_path)
    first_action = record_action(first, "APPROVE", operator_name="alice")
    payload = first_action.model_dump(mode="python")
    payload["sequence_index"] = 1
    payload["previous_action_id"] = first_action.action_id
    payload["readiness_fingerprint"] = "f" * 64
    fingerprint = new_rollout_start_authorization_action_fingerprint(payload)
    payload["action_id"] = "NSAA-" + fingerprint[:24]
    payload["output_fingerprint"] = fingerprint
    mismatched = NewRolloutStartAuthorizationActionEvidence.model_validate(payload)
    with pytest.raises(NewRolloutStartAuthorizationManifestError) as exc:
        append_new_rollout_start_authorization_action(first.journal_path, mismatched)
    assert "READINESS_MISMATCH" in str(exc.value)


async def test_withdraw_after_authorization_is_terminal(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    record_action(ctx, "WITHDRAW", operator_name="carol", now=P9M_NOW)
    state = replay_new_rollout_start_authorization_journal(ctx.journal_path)
    assert state.lifecycle is NewRolloutStartAuthorizationLifecycle.WITHDRAWN
    with pytest.raises(Exception) as exc:
        record_action(ctx, "APPROVE", operator_name="dana")
    assert "CLOSED" in str(exc.value)


async def test_tampered_journal_row_rejected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    line = ctx.journal_path.read_text(encoding="utf-8").splitlines()[0]
    document = json.loads(line)
    document["new_rollout_start_authorization_action"]["readiness_id"] = (
        "NRRE-" + "0" * 24
    )
    ctx.journal_path.write_text(json.dumps(document) + "\n", encoding="utf-8")
    with pytest.raises(NewRolloutStartAuthorizationManifestError) as exc:
        read_new_rollout_start_authorization_journal(ctx.journal_path)
    assert "CORRUPT" in str(exc.value) or "UNSAFE" in str(exc.value)
