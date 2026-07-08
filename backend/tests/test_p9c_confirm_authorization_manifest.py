from __future__ import annotations

import json
from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    CandidateConfirmAuthorizationBuildError,
    build_confirm_authorization_action,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    CandidateConfirmAuthorizationManifestError,
    append_confirm_authorization_action,
    read_confirm_authorization_journal,
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationAction,
    ConfirmAuthorizationLifecycle,
)
from backend.tests.p9c_fixtures import (
    P9C_NOW,
    authorize,
    confirm_candidate_context,
    record_action,
)


def test_empty_journal_is_pending(tmp_path):
    state = replay_confirm_authorization_journal(tmp_path / "auth.jsonl")
    assert state.lifecycle is ConfirmAuthorizationLifecycle.PENDING
    assert state.action_count == 0
    assert state.confirm_candidate_id is None


def test_chain_and_lifecycle_progression(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    path = ctx.authorization_journal
    record_action(path, ctx.candidate, "APPROVE", operator_name="alice")
    state = replay_confirm_authorization_journal(path)
    assert state.lifecycle is ConfirmAuthorizationLifecycle.PARTIALLY_APPROVED
    assert state.first_approved_at == P9C_NOW

    record_action(
        path, ctx.candidate, "APPROVE", operator_name="bob", now=P9C_NOW + timedelta(hours=1)
    )
    state = replay_confirm_authorization_journal(path)
    assert state.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED
    assert state.approver_names == ["alice", "bob"]
    # The TTL window cannot be reset by a later approval.
    assert state.first_approved_at == P9C_NOW

    actions = read_confirm_authorization_journal(path)
    assert [a.sequence_index for a in actions] == [0, 1]
    assert actions[1].previous_action_id == actions[0].action_id
    assert all(a.transition_applied is False for a in actions)
    assert all(a.rollback_executed is False for a in actions)


def test_duplicate_approver_rejected(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    assert "DUPLICATE_APPROVER" in str(exc.value)


def test_approve_after_authorized_rejected(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="carol")
    assert "ALREADY_AUTHORIZED" in str(exc.value)


def test_reject_closes_the_journal(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(
        ctx.authorization_journal, ctx.candidate, "REJECT", operator_name="alice", reason="no"
    )
    state = replay_confirm_authorization_journal(ctx.authorization_journal)
    assert state.lifecycle is ConfirmAuthorizationLifecycle.REJECTED
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="bob")
    assert "CLOSED" in str(exc.value)


def test_withdraw_after_authorized_is_allowed(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P9C_NOW + timedelta(hours=2),
    )
    state = replay_confirm_authorization_journal(ctx.authorization_journal)
    assert state.lifecycle is ConfirmAuthorizationLifecycle.WITHDRAWN
    assert state.withdrawn_by == "carol"


def test_expired_window_blocks_new_approval(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        record_action(
            ctx.authorization_journal,
            ctx.candidate,
            "APPROVE",
            operator_name="bob",
            now=P9C_NOW + timedelta(hours=25),
        )
    assert "EXPIRED" in str(exc.value)


def test_journal_row_tamper_detected(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    path = ctx.authorization_journal
    record_action(path, ctx.candidate, "APPROVE", operator_name="alice")
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    line["confirm_authorization_action"]["operator_action"]["operator_name"] = "mallory"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(CandidateConfirmAuthorizationManifestError) as exc:
        read_confirm_authorization_journal(path)
    assert "CORRUPT" in str(exc.value)


def test_idempotent_append(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    path = ctx.authorization_journal
    evidence = build_confirm_authorization_action(
        ctx.candidate,
        ConfirmAuthorizationAction.APPROVE,
        now=P9C_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=replay_confirm_authorization_journal(path),
    )
    append_confirm_authorization_action(path, evidence)
    append_confirm_authorization_action(path, evidence)
    assert len(read_confirm_authorization_journal(path)) == 1


def test_journal_bound_to_a_single_candidate(tmp_path):
    first = confirm_candidate_context(tmp_path / "a", reviewer="alice")
    other = confirm_candidate_context(tmp_path / "b", reviewer="dana")
    assert first.candidate.confirm_candidate_id != other.candidate.confirm_candidate_id
    record_action(first.authorization_journal, first.candidate, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        record_action(first.authorization_journal, other.candidate, "APPROVE", operator_name="bob")
    assert "CANDIDATE_MISMATCH" in str(exc.value)
