from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    CandidateResetAuthorizationContractError,
    assert_reset_authorized,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    CandidateResetAuthorizationBuildError,
    ResetAuthorizationPolicy,
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationLifecycle,
    ResetAuthorizationStatus as Status,
)
from backend.tests.p9h_fixtures import (
    P9H_AFTER_TTL,
    P9H_NOW,
    authorize,
    live_activation_state,
    matching_activation_state,
    not_rolled_back_activation_state,
    record_action,
    reset_context,
    stale_adoption_activation_state,
    stale_gate_activation_state,
    stale_transition_activation_state,
    wrong_output_mode_activation_state,
)


pytestmark = pytest.mark.asyncio


def _evaluate(ctx, *, now=P9H_NOW, ccv=True, state=None, policy=None, **kwargs):
    return evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=ccv,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=state or live_activation_state(ctx),
        now=now,
        policy=policy,
        **kwargs,
    )


async def test_live_journal_is_rolled_back(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    state = live_activation_state(ctx)
    assert state.current_state.value == "ROLLED_BACK"
    assert state.output_mode.value == "NONE"
    assert ctx.close_evidence.applied_transition_id == state.last_transition_id


async def test_no_approvals_is_pending(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 0
    assert evidence.expires_at is None


async def test_one_approval_is_partially_approved(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PARTIALLY_APPROVED
    assert evidence.approval_count == 1
    assert evidence.expires_at == P9H_NOW + timedelta(hours=24)


async def test_two_distinct_approvals_authorize(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.RESET_AUTHORIZED
    assert evidence.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED
    assert evidence.approver_ids == ["alice", "bob"]
    assert evidence.activation_binding_verified is True
    assert evidence.chain_close_verified is True
    assert evidence.reset_applied is False
    assert evidence.transition_applied is False
    assert evidence.rollback_executed is False
    assert_reset_authorized(evidence)


async def test_duplicate_approver_fails_closed(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateResetAuthorizationBuildError) as exc:
        record_action(ctx, "APPROVE", operator_name="alice")
    assert "DUPLICATE_APPROVER" in str(exc.value)


async def test_reject_is_terminal(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    record_action(ctx, "REJECT", operator_name="alice", reason="not now")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_REJECTED
    assert evidence.rejected_by == "alice"
    with pytest.raises(CandidateResetAuthorizationBuildError) as exc:
        record_action(ctx, "APPROVE", operator_name="bob")
    assert "CLOSED" in str(exc.value)
    with pytest.raises(CandidateResetAuthorizationContractError):
        assert_reset_authorized(evidence)


async def test_withdraw_is_terminal(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    record_action(ctx, "WITHDRAW", operator_name="alice", reason="stand down")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN
    assert evidence.withdrawn_by == "alice"


async def test_withdraw_after_authorization_revokes(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    record_action(
        ctx, "WITHDRAW", operator_name="carol", now=P9H_NOW + timedelta(hours=2)
    )
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN


async def test_ttl_expiry_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, now=P9H_AFTER_TTL)
    assert evidence.status is Status.AUTHORIZATION_EXPIRED


async def test_expired_cannot_be_refreshed_by_new_approval(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    with pytest.raises(CandidateResetAuthorizationBuildError) as exc:
        record_action(
            ctx, "APPROVE", operator_name="bob", now=P9H_NOW + timedelta(hours=25)
        )
    assert "EXPIRED" in str(exc.value)


async def test_custom_ttl_policy(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    policy = ResetAuthorizationPolicy(approval_ttl_hours=48)
    authorize(ctx, policy=policy)
    evidence = _evaluate(ctx, now=P9H_NOW + timedelta(hours=25), policy=policy)
    assert evidence.status is Status.RESET_AUTHORIZED


async def test_chain_not_closed_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, ccv=False)
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9H_ROLLBACK_CHAIN_NOT_CLOSED" in evidence.reason_codes


async def test_not_rolled_back_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, state=not_rolled_back_activation_state(ctx.close_evidence))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9H_ACTIVATION_STATE_NOT_ROLLED_BACK" in evidence.reason_codes


async def test_wrong_output_mode_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, state=wrong_output_mode_activation_state(ctx.close_evidence))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9H_ACTIVATION_STATE_NOT_ROLLED_BACK" in evidence.reason_codes


async def test_stale_transition_binding_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, state=stale_transition_activation_state(ctx.close_evidence))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.activation_binding_verified is False
    assert "P9H_ACTIVATION_TRANSITION_BINDING_MISMATCH" in evidence.reason_codes


async def test_stale_adoption_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, state=stale_adoption_activation_state(ctx.close_evidence))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9H_ADOPTION_BINDING_MISMATCH" in evidence.reason_codes


async def test_stale_source_gate_blocks(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    evidence = _evaluate(ctx, state=stale_gate_activation_state(ctx.close_evidence))
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9H_SOURCE_GATE_BINDING_MISMATCH" in evidence.reason_codes


@pytest.mark.parametrize(
    "kwargs,marker",
    [
        ({"reset_execution_requested": True}, "RESET_EXECUTION_FORBIDDEN"),
        ({"ranking_replacement_requested": True}, "RANKING_REPLACEMENT_FORBIDDEN"),
    ],
)
async def test_forbidden_requests_rejected(p9b_database, tmp_path, kwargs, marker):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    with pytest.raises(CandidateResetAuthorizationBuildError) as exc:
        _evaluate(ctx, **kwargs)
    assert marker in str(exc.value)


async def test_naive_now_rejected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    with pytest.raises(CandidateResetAuthorizationBuildError) as exc:
        _evaluate(ctx, now=datetime(2026, 7, 8, 17, 0))
    assert "TIME_NOT_AWARE" in str(exc.value)
