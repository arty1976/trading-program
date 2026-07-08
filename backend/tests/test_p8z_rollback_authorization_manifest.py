from __future__ import annotations

import json
from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    CandidateRollbackAuthorizationBuildError,
    build_rollback_authorization_action,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    CandidateRollbackAuthorizationManifestError,
    append_rollback_authorization_action,
    read_rollback_authorization_journal,
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RollbackAuthorizationAction,
    RollbackAuthorizationLifecycle,
)
from backend.tests.p8z_fixtures import (
    P8Z_NOW,
    authorize,
    record_action,
    rollback_candidate,
)


def _journal(tmp_path):
    return tmp_path / "authorization.jsonl"


def test_empty_journal_is_pending(tmp_path):
    state = replay_rollback_authorization_journal(_journal(tmp_path))
    assert state.lifecycle is RollbackAuthorizationLifecycle.PENDING
    assert state.action_count == 0
    assert state.candidate_id is None


def test_chain_and_lifecycle_progression(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "APPROVE", operator_name="alice")
    state = replay_rollback_authorization_journal(path)
    assert state.lifecycle is RollbackAuthorizationLifecycle.PARTIALLY_APPROVED
    assert state.approver_names == ["alice"]
    assert state.first_approved_at == P8Z_NOW

    record_action(
        path, candidate, "APPROVE", operator_name="bob", now=P8Z_NOW + timedelta(hours=1)
    )
    state = replay_rollback_authorization_journal(path)
    assert state.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED
    assert state.approver_names == ["alice", "bob"]
    # first_approved_at stays the earliest approval: the TTL window cannot be reset.
    assert state.first_approved_at == P8Z_NOW

    actions = read_rollback_authorization_journal(path)
    assert [a.sequence_index for a in actions] == [0, 1]
    assert actions[1].previous_action_id == actions[0].action_id


def test_duplicate_approver_rejected(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        record_action(path, candidate, "APPROVE", operator_name="alice")
    assert "DUPLICATE_APPROVER" in str(exc.value)


def test_approve_after_authorized_rejected(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        record_action(path, candidate, "APPROVE", operator_name="carol")
    assert "ALREADY_AUTHORIZED" in str(exc.value)


def test_reject_closes_the_journal(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "REJECT", operator_name="alice", reason="not needed")
    state = replay_rollback_authorization_journal(path)
    assert state.lifecycle is RollbackAuthorizationLifecycle.REJECTED
    assert state.rejected_by == "alice"
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        record_action(path, candidate, "APPROVE", operator_name="bob")
    assert "CLOSED" in str(exc.value)


def test_withdraw_after_authorized_is_allowed(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    record_action(
        path,
        candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P8Z_NOW + timedelta(hours=2),
    )
    state = replay_rollback_authorization_journal(path)
    assert state.lifecycle is RollbackAuthorizationLifecycle.WITHDRAWN
    assert state.withdrawn_by == "carol"


def test_expired_approval_window_blocks_new_approval(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        record_action(
            path,
            candidate,
            "APPROVE",
            operator_name="bob",
            now=P8Z_NOW + timedelta(hours=25),
        )
    assert "EXPIRED" in str(exc.value)


def test_journal_row_tamper_detected(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "APPROVE", operator_name="alice")
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    line["rollback_authorization_action"]["operator_action"]["operator_name"] = "mallory"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    with pytest.raises(CandidateRollbackAuthorizationManifestError) as exc:
        read_rollback_authorization_journal(path)
    assert "CORRUPT" in str(exc.value)


def test_idempotent_append_of_same_action(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    evidence = build_rollback_authorization_action(
        candidate,
        RollbackAuthorizationAction.APPROVE,
        now=P8Z_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=replay_rollback_authorization_journal(path),
    )
    append_rollback_authorization_action(path, evidence)
    append_rollback_authorization_action(path, evidence)
    assert len(read_rollback_authorization_journal(path)) == 1


def test_journal_bound_to_a_single_candidate(tmp_path):
    path = _journal(tmp_path)
    first = rollback_candidate("breach")
    other = rollback_candidate("other-breach")
    assert first.candidate_id != other.candidate_id
    record_action(path, first, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        record_action(path, other, "APPROVE", operator_name="bob")
    assert "CANDIDATE_MISMATCH" in str(exc.value)
