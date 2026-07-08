from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    CandidateRollbackAuthorizationContractError,
    assert_request_rollback_authorized,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    CandidateRollbackAuthorizationBuildError,
    RollbackAuthorizationPolicy,
    evaluate_request_rollback_authorization,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RollbackAuthorizationLifecycle,
    RollbackAuthorizationStatus as Status,
)
from backend.tests.p8z_fixtures import (
    P8Z_NOW,
    attention_candidate,
    authorize,
    matching_activation_state,
    record_action,
    rolled_back_activation_state,
    rollback_candidate,
    stale_adoption_activation_state,
    stale_gate_activation_state,
    stale_transition_activation_state,
)


def _journal(tmp_path):
    return tmp_path / "authorization.jsonl"


def _evaluate(path, candidate, activation_state, *, now=P8Z_NOW, policy=None):
    return evaluate_request_rollback_authorization(
        candidate,
        replay_rollback_authorization_journal(path),
        activation_state,
        now=now,
        policy=policy,
    )


def test_no_approvals_is_pending(tmp_path):
    candidate = rollback_candidate()
    evidence = _evaluate(_journal(tmp_path), candidate, matching_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 0
    assert evidence.first_approved_at is None
    assert evidence.expires_at is None


def test_single_approval_is_pending(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "APPROVE", operator_name="alice")
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 1
    assert evidence.expires_at == P8Z_NOW + timedelta(hours=24)


def test_two_distinct_approvals_authorize(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.REQUEST_ROLLBACK_AUTHORIZED
    assert evidence.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED
    assert evidence.approver_names == ["alice", "bob"]
    assert evidence.activation_binding_verified is True
    # Authorization is permission for a manual P8U run, never an execution.
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert_request_rollback_authorized(evidence)


def test_attention_candidate_can_also_authorize(tmp_path):
    path = _journal(tmp_path)
    candidate = attention_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.REQUEST_ROLLBACK_AUTHORIZED


def test_rejected_lifecycle(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "REJECT", operator_name="alice", reason="false alarm")
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_REJECTED
    assert evidence.rejected_by == "alice"
    with pytest.raises(CandidateRollbackAuthorizationContractError) as exc:
        assert_request_rollback_authorized(evidence)
    assert "NOT_AUTHORIZED" in str(exc.value)


def test_withdrawn_lifecycle(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    record_action(path, candidate, "WITHDRAW", operator_name="alice", reason="stand down")
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN
    assert evidence.withdrawn_by == "alice"


def test_withdraw_after_authorized_revokes(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    record_action(
        path, candidate, "WITHDRAW", operator_name="carol", now=P8Z_NOW + timedelta(hours=2)
    )
    evidence = _evaluate(path, candidate, matching_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN


def test_expiry_after_ttl_even_with_quorum(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(
        path,
        candidate,
        matching_activation_state(candidate),
        now=P8Z_NOW + timedelta(hours=25),
    )
    assert evidence.status is Status.AUTHORIZATION_EXPIRED


def test_custom_ttl_policy(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    policy = RollbackAuthorizationPolicy(approval_ttl_hours=48)
    authorize(path, candidate, policy=policy)
    evidence = _evaluate(
        path,
        candidate,
        matching_activation_state(candidate),
        now=P8Z_NOW + timedelta(hours=25),
        policy=policy,
    )
    assert evidence.status is Status.REQUEST_ROLLBACK_AUTHORIZED


def test_stale_activation_transition_blocks(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, stale_transition_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.activation_binding_verified is False
    assert "activation_transition_id" in evidence.missing_inputs
    assert "P8Z_ACTIVATION_TRANSITION_BINDING_MISMATCH" in evidence.reason_codes


def test_stale_adoption_blocks(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, stale_adoption_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P8Z_ADOPTION_BINDING_MISMATCH" in evidence.reason_codes


def test_stale_source_gate_blocks(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, stale_gate_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P8Z_SOURCE_GATE_BINDING_MISMATCH" in evidence.reason_codes


def test_non_shadow_active_journal_blocks(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = _evaluate(path, candidate, rolled_back_activation_state(candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P8Z_ACTIVATION_STATE_NOT_SHADOW_ACTIVE" in evidence.reason_codes


def test_journal_candidate_mismatch_blocks(tmp_path):
    path = _journal(tmp_path)
    first = rollback_candidate("breach")
    other = rollback_candidate("other-breach")
    authorize(path, first)
    evidence = evaluate_request_rollback_authorization(
        other,
        replay_rollback_authorization_journal(path),
        matching_activation_state(other),
        now=P8Z_NOW,
    )
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P8Z_JOURNAL_CANDIDATE_MISMATCH" in evidence.reason_codes


def test_rollback_execution_request_is_forbidden(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        _evaluate_forbidden(path, candidate, rollback_execution=True)
    assert "ROLLBACK_EXECUTION_FORBIDDEN" in str(exc.value)


def test_ranking_replacement_request_is_forbidden(tmp_path):
    path = _journal(tmp_path)
    candidate = rollback_candidate()
    authorize(path, candidate)
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        _evaluate_forbidden(path, candidate, ranking_replacement=True)
    assert "RANKING_REPLACEMENT_FORBIDDEN" in str(exc.value)


def _evaluate_forbidden(path, candidate, *, rollback_execution=False, ranking_replacement=False):
    return evaluate_request_rollback_authorization(
        candidate,
        replay_rollback_authorization_journal(path),
        matching_activation_state(candidate),
        now=P8Z_NOW,
        rollback_execution_requested=rollback_execution,
        ranking_replacement_requested=ranking_replacement,
    )


def test_naive_now_rejected(tmp_path):
    from datetime import datetime

    candidate = rollback_candidate()
    with pytest.raises(CandidateRollbackAuthorizationBuildError) as exc:
        evaluate_request_rollback_authorization(
            candidate,
            replay_rollback_authorization_journal(_journal(tmp_path)),
            matching_activation_state(candidate),
            now=datetime(2026, 7, 8, 11, 0),
        )
    assert "TIME_NOT_AWARE" in str(exc.value)
