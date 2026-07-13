from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    NewRolloutStartAuthorizationContractError,
    assert_new_rollout_start_authorized,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    NewRolloutStartAuthorizationBuildError,
    NewRolloutStartAuthorizationPolicy,
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationLifecycle,
    NewRolloutStartAuthorizationStatus as Status,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.tests.p9m_fixtures import (
    P9M_AFTER_TTL,
    P9M_NOW,
    authorization_context,
    authorize_start,
    blocked_authorization_context,
    disputed_authorization_context,
    record_action,
    revoked_authorization_context,
)


pytestmark = pytest.mark.asyncio


def _evaluate(ctx, *, now=P9M_NOW, live_lineage=None, policy=None, **kwargs):
    return evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=live_lineage or ctx.live_activation_lineage(),
        now=now,
        policy=policy,
        **kwargs,
    )


async def test_live_journal_is_disabled_none(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    head = ctx.live_activation_lineage()[-1]
    assert head.action is RankingActivationAction.RESET
    assert head.to_state is RankingRolloutActivationState.DISABLED
    assert head.output_mode is RankingRolloutOutputMode.NONE
    assert head.transition_id == ctx.readiness.reset_transition_id
    assert head.previous_transition_id == ctx.readiness.confirm_transition_id


async def test_no_approvals_is_pending(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PENDING
    assert evidence.approval_count == 0
    assert evidence.expires_at is None
    assert evidence.start_authorized is False


async def test_one_approval_is_partially_approved(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_PARTIALLY_APPROVED
    assert evidence.approval_count == 1
    assert evidence.expires_at == P9M_NOW + timedelta(hours=24)


async def test_two_distinct_approvals_authorize(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.NEW_ROLLOUT_START_AUTHORIZED
    assert evidence.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
    assert evidence.approver_ids == ["alice", "bob"]
    assert evidence.readiness_verified is True
    assert evidence.activation_binding_verified is True
    assert evidence.lineage_verified is True
    assert evidence.rollout_started is False
    assert evidence.transition_applied is False
    assert evidence.arm_dry_run_applied is False
    assert evidence.dry_run_armed is False
    assert_new_rollout_start_authorized(evidence)


async def test_duplicate_approver_fails_closed(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        record_action(ctx, "APPROVE", operator_name="alice")
    assert "DUPLICATE_APPROVER" in str(exc.value)


async def test_reject_is_terminal(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "REJECT", operator_name="alice", reason="not now")
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_REJECTED
    assert evidence.rejected_by == "alice"
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        record_action(ctx, "APPROVE", operator_name="bob")
    assert "CLOSED" in str(exc.value)
    with pytest.raises(NewRolloutStartAuthorizationContractError):
        assert_new_rollout_start_authorized(evidence)


async def test_withdraw_after_authorization_revokes(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    record_action(ctx, "WITHDRAW", operator_name="carol", now=P9M_NOW + timedelta(hours=2))
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_WITHDRAWN
    assert evidence.withdrawn_by == "carol"


async def test_reject_after_authorization_forbidden(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        record_action(ctx, "REJECT", operator_name="carol")
    assert "REJECT_AFTER_AUTHORIZATION_FORBIDDEN" in str(exc.value)


async def test_ttl_expiry_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    evidence = _evaluate(ctx, now=P9M_AFTER_TTL)
    assert evidence.status is Status.AUTHORIZATION_EXPIRED


async def test_expired_cannot_be_refreshed_by_new_approval(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    record_action(ctx, "APPROVE", operator_name="alice")
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        record_action(
            ctx,
            "APPROVE",
            operator_name="bob",
            now=P9M_NOW + timedelta(hours=25),
        )
    assert "EXPIRED" in str(exc.value)


async def test_custom_ttl_policy(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    policy = NewRolloutStartAuthorizationPolicy(approval_ttl_hours=48)
    authorize_start(ctx, policy=policy)
    evidence = _evaluate(ctx, now=P9M_NOW + timedelta(hours=25), policy=policy)
    assert evidence.status is Status.NEW_ROLLOUT_START_AUTHORIZED


async def test_p9l_blocked_readiness_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await blocked_authorization_context(upstream, session, tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.readiness_verified is False
    assert "P9M_READINESS_NOT_READY" in evidence.reason_codes


async def test_p9l_dispute_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await disputed_authorization_context(upstream, session, tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.readiness_verified is False


async def test_p9k_revocation_blocks_via_p9l(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await revoked_authorization_context(upstream, session, tmp_path)
    evidence = _evaluate(ctx)
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.readiness_verified is False


async def test_reset_head_drift_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    drifted = ctx.live_activation_lineage()[:-1]
    evidence = _evaluate(ctx, live_lineage=drifted)
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert evidence.activation_binding_verified is False
    assert "P9M_ACTIVATION_HEAD_DRIFT" in evidence.reason_codes


async def test_arm_dry_run_already_applied_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    live = ctx.live_activation_lineage()
    head = live[-1].model_copy(
        update={
            "action": RankingActivationAction.ARM_DRY_RUN,
            "to_state": RankingRolloutActivationState.DRY_RUN_ARMED,
            "output_mode": RankingRolloutOutputMode.DRY_RUN,
        }
    )
    evidence = _evaluate(ctx, live_lineage=live[:-1] + [head])
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9M_ARM_DRY_RUN_ALREADY_APPLIED" in evidence.reason_codes


async def test_source_gate_mismatch_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    live = ctx.live_activation_lineage()
    head = live[-1].model_copy(update={"source_gate_id": "CRRG-" + "0" * 24})
    evidence = _evaluate(ctx, live_lineage=live[:-1] + [head])
    assert evidence.status is Status.AUTHORIZATION_BLOCKED
    assert "P9M_SOURCE_GATE_BINDING_MISMATCH" in evidence.reason_codes


@pytest.mark.parametrize(
    "kwargs,marker",
    [
        ({"rollout_start_requested": True}, "ROLLOUT_START_REQUESTED_FORBIDDEN"),
        ({"arm_dry_run_requested": True}, "ARM_DRY_RUN_REQUESTED_FORBIDDEN"),
        ({"ranking_replacement_requested": True}, "RANKING_REPLACEMENT_REQUESTED_FORBIDDEN"),
        ({"order_intent_requested": True}, "ORDER_INTENT_REQUESTED_FORBIDDEN"),
        ({"oms_submit_requested": True}, "OMS_SUBMIT_REQUESTED_FORBIDDEN"),
        ({"kis_path_requested": True}, "KIS_PATH_REQUESTED_FORBIDDEN"),
    ],
)
async def test_forbidden_requests_rejected(
    p9b_database, p9l_database, tmp_path, kwargs, marker
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        _evaluate(ctx, **kwargs)
    assert marker in str(exc.value)


async def test_naive_now_rejected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    with pytest.raises(NewRolloutStartAuthorizationBuildError) as exc:
        _evaluate(ctx, now=datetime(2026, 7, 8, 22, 0))
    assert "TIME_NOT_AWARE" in str(exc.value)
