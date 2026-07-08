from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    CandidateConfirmAuthorizationContractError,
    assert_confirm_rollback_authorized,
)
from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    CandidateConfirmAuthorizationBuildError,
    ConfirmAuthorizationPolicy,
    evaluate_confirm_rollback_authorization,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmAuthorizationLifecycle,
    ConfirmAuthorizationStatus as Status,
)
from backend.tests.p9c_fixtures import (
    P9C_NOW,
    activation_state,
    authorize,
    confirm_candidate_context,
    record_action,
    rolled_back_activation_state,
    shadow_active_activation_state,
    stale_adoption_activation_state,
    stale_gate_activation_state,
    stale_transition_activation_state,
)


def _evaluate(ctx, *, now=P9C_NOW, state=None, policy=None, **kwargs):
    return evaluate_confirm_rollback_authorization(
        ctx.candidate,
        replay_confirm_authorization_journal(ctx.authorization_journal),
        state or activation_state(ctx),
        now=now,
        policy=policy,
        **kwargs,
    )


def test_live_journal_is_rollback_requested(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    state = activation_state(ctx)
    assert state.current_state.value == "ROLLBACK_REQUESTED"
    assert state.output_mode.value == "LEGACY_ONLY"
    assert ctx.candidate.source_transition_id == state.last_transition_id


def test_no_approvals_is_pending(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 0
    assert evidence.expires_at is None


def test_single_approval_is_pending(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(ctx.authorization_journal, ctx.candidate, "APPROVE", operator_name="alice")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 1
    assert evidence.expires_at == P9C_NOW + timedelta(hours=24)


def test_two_distinct_approvals_authorize(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.CONFIRM_ROLLBACK_AUTHORIZED
    assert evidence.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED
    assert evidence.approver_names == ["alice", "bob"]
    assert evidence.activation_binding_verified is True
    assert evidence.authorized_action == "CONFIRM_ROLLBACK"
    assert evidence.authorized_from_state == "ROLLBACK_REQUESTED"
    assert evidence.authorized_to_state == "ROLLED_BACK"
    # Authorization is permission for a manual P8U run, never an execution.
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.network_calls == 0
    assert_confirm_rollback_authorized(evidence)


def test_lineage_ids_are_carried_through(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx)
    assert evidence.apply_id == ctx.applied.apply_id
    assert evidence.request_authorization_id == ctx.applied.evidence.authorization_id
    assert evidence.monitoring_candidate_id == ctx.applied.evidence.candidate_id
    assert evidence.summary_id == ctx.applied.evidence.summary_id
    assert evidence.source_transition_id == ctx.applied.evidence.applied_transition_id


def test_rejected_lifecycle(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(
        ctx.authorization_journal, ctx.candidate, "REJECT", operator_name="alice", reason="no"
    )
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_REJECTED
    assert evidence.rejected_by == "alice"
    with pytest.raises(CandidateConfirmAuthorizationContractError) as exc:
        assert_confirm_rollback_authorized(evidence)
    assert "NOT_AUTHORIZED" in str(exc.value)


def test_withdrawn_lifecycle(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    record_action(
        ctx.authorization_journal, ctx.candidate, "WITHDRAW", operator_name="alice", reason="stop"
    )
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN
    assert evidence.withdrawn_by == "alice"


def test_withdraw_after_authorized_revokes(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P9C_NOW + timedelta(hours=2),
    )
    assert _evaluate(ctx).status is Status.AUTHORIZATION_WITHDRAWN


def test_expiry_after_ttl_even_with_quorum(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, now=P9C_NOW + timedelta(hours=25))
    assert evidence.status is Status.AUTHORIZATION_EXPIRED


def test_custom_ttl_policy(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    policy = ConfirmAuthorizationPolicy(approval_ttl_hours=48)
    authorize(ctx.authorization_journal, ctx.candidate, policy=policy)
    evidence = _evaluate(ctx, now=P9C_NOW + timedelta(hours=25), policy=policy)
    assert evidence.status is Status.CONFIRM_ROLLBACK_AUTHORIZED


def test_shadow_active_journal_blocks(tmp_path):
    """CONFIRM_ROLLBACK is not legal from SHADOW_ACTIVE."""
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, state=shadow_active_activation_state(ctx.candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9C_ACTIVATION_STATE_NOT_ROLLBACK_REQUESTED" in evidence.reason_codes


def test_already_rolled_back_journal_blocks(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, state=rolled_back_activation_state(ctx.candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED


def test_stale_transition_binding_blocks(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, state=stale_transition_activation_state(ctx.candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.activation_binding_verified is False
    assert "source_transition_id" in evidence.missing_inputs
    assert "P9C_ACTIVATION_TRANSITION_BINDING_MISMATCH" in evidence.reason_codes


def test_stale_adoption_blocks(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, state=stale_adoption_activation_state(ctx.candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9C_ADOPTION_BINDING_MISMATCH" in evidence.reason_codes


def test_stale_source_gate_blocks(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = _evaluate(ctx, state=stale_gate_activation_state(ctx.candidate))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9C_SOURCE_GATE_BINDING_MISMATCH" in evidence.reason_codes


def test_journal_candidate_mismatch_blocks(tmp_path):
    first = confirm_candidate_context(tmp_path / "a", reviewer="alice")
    other = confirm_candidate_context(tmp_path / "b", reviewer="dana")
    assert first.candidate.confirm_candidate_id != other.candidate.confirm_candidate_id
    authorize(first.authorization_journal, first.candidate)
    evidence = evaluate_confirm_rollback_authorization(
        other.candidate,
        replay_confirm_authorization_journal(first.authorization_journal),
        activation_state(other),
        now=P9C_NOW,
    )
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9C_JOURNAL_CANDIDATE_MISMATCH" in evidence.reason_codes


@pytest.mark.parametrize(
    "kwargs,marker",
    [
        ({"rollback_execution_requested": True}, "ROLLBACK_EXECUTION_FORBIDDEN"),
        ({"ranking_replacement_requested": True}, "RANKING_REPLACEMENT_FORBIDDEN"),
    ],
)
def test_forbidden_requests_rejected(tmp_path, kwargs, marker):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        _evaluate(ctx, **kwargs)
    assert marker in str(exc.value)


def test_naive_now_rejected(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    with pytest.raises(CandidateConfirmAuthorizationBuildError) as exc:
        _evaluate(ctx, now=datetime(2026, 7, 8, 14, 0))
    assert "TIME_NOT_AWARE" in str(exc.value)
