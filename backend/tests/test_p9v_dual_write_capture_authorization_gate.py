from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    DualWriteCaptureAuthorizationBuildError,
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationLifecycle,
    DualWriteCaptureAuthorizationStatus,
)
from backend.tests.p9v_fixtures import (
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9V_AFTER_COOLDOWN,
    P9V_AFTER_TTL,
    P9V_AT_COOLDOWN,
    P9V_AT_TTL,
    P9V_BEFORE_COOLDOWN,
    P9V_NOW,
    blocked_context_p9v,
    changed_prerequisite_policy,
    clean_context_p9v,
    confirm,
    initiate,
    p9v_policy,
    reject,
    withdraw,
)


pytestmark = pytest.mark.asyncio

AUTHORIZED = DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
AWAITING = (
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_AWAITING_CONFIRMATION
)
PENDING = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_PENDING
BLOCKED = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_BLOCKED
REJECTED = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_REJECTED
WITHDRAWN = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_WITHDRAWN
EXPIRED = DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_EXPIRED


def _evaluate(ctx, *, now=P9V_NOW, stored=None, prerequisites=None, **kwargs):
    return evaluate_dual_write_capture_authorization(
        ctx.stored if stored is None else stored,
        journal_state=replay_dual_write_capture_authorization_journal(
            ctx.journal_path
        ),
        prerequisites=ctx.prerequisites if prerequisites is None else prerequisites,
        now=now,
        policy=ctx.policy,
        **kwargs,
    )


async def test_empty_journal_is_capture_authorization_pending(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        evidence = _evaluate(ctx)

    assert evidence.status is PENDING
    assert evidence.lifecycle is DualWriteCaptureAuthorizationLifecycle.PENDING
    assert evidence.completed_confirmation_count == 0
    assert evidence.dual_write_capture_authorized is False
    assert evidence.required_operator_count == 1
    assert evidence.required_confirmation_count == 2


async def test_single_initiate_awaits_confirmation(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        record = initiate(ctx)
        evidence = _evaluate(ctx)

    assert evidence.status is AWAITING
    assert evidence.lifecycle is DualWriteCaptureAuthorizationLifecycle.INITIATED
    assert evidence.completed_confirmation_count == 1
    assert evidence.dual_write_capture_authorized is False
    assert evidence.initiated_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.confirmed_by_principal_id is None
    assert evidence.initiated_at == P9V_NOW
    assert evidence.earliest_confirm_at == P9V_AT_COOLDOWN
    assert evidence.expires_at == P9V_AT_TTL
    assert record.action_id.startswith("DCAA-")


async def test_same_operator_confirm_after_cooldown_authorizes(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)

    assert evidence.status is AUTHORIZED
    assert evidence.lifecycle is DualWriteCaptureAuthorizationLifecycle.AUTHORIZED
    assert evidence.dual_write_capture_authorized is True
    assert evidence.completed_confirmation_count == 2
    assert evidence.initiated_by_principal_id == evidence.confirmed_by_principal_id
    assert evidence.confirmed_by_principal_id == DESIGNATED_OPERATOR
    assert evidence.cooldown_satisfied is True
    assert evidence.authorization_within_ttl is True
    assert evidence.same_principal_verified is True
    assert evidence.authorization_id.startswith("DCAE-")
    assert evidence.observed_activation_state.value == "SHADOW_ACTIVE"
    assert evidence.observed_output_mode.value == "DUAL_WRITE_SHADOW"
    assert evidence.observed_activation_head == evidence.shadow_activation_transition_id


async def test_confirm_exactly_at_cooldown_boundary_is_allowed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AT_COOLDOWN)
        evidence = _evaluate(ctx, now=P9V_AT_COOLDOWN)

    assert evidence.confirmed_at == evidence.earliest_confirm_at
    assert evidence.status is AUTHORIZED


async def test_confirm_before_cooldown_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9V_BEFORE_COOLDOWN)
        evidence = _evaluate(ctx, now=P9V_BEFORE_COOLDOWN)

    assert "P9V_COOLDOWN_NOT_ELAPSED" in str(excinfo.value)
    assert evidence.status is AWAITING
    assert evidence.dual_write_capture_authorized is False


async def test_confirm_exactly_at_ttl_boundary_is_allowed(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AT_TTL)
        evidence = _evaluate(ctx, now=P9V_AT_TTL)

    assert evidence.confirmed_at == evidence.expires_at
    assert evidence.status is AUTHORIZED


async def test_confirm_after_ttl_expires(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9V_AFTER_TTL)
        evidence = _evaluate(ctx, now=P9V_AFTER_TTL)

    assert "P9V_AUTHORIZATION_EXPIRED" in str(excinfo.value)
    assert evidence.status is EXPIRED
    assert evidence.authorization_within_ttl is False


async def test_another_operator_cannot_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            initiate(ctx, operator_principal_id=OTHER_OPERATOR)
        evidence = _evaluate(ctx)

    assert "P9V_PRINCIPAL_MISMATCH" in str(excinfo.value)
    assert evidence.status is PENDING


async def test_another_operator_cannot_confirm(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9V_AFTER_COOLDOWN, operator_principal_id=OTHER_OPERATOR)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)

    assert "P9V_PRINCIPAL_MISMATCH" in str(excinfo.value)
    assert evidence.status is AWAITING


async def test_blocked_p9u_source_blocks_p9v(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await blocked_context_p9v(session, tmp_path)
        evidence = _evaluate(ctx)

    assert evidence.status is BLOCKED
    assert evidence.readiness_verified is False
    assert evidence.dual_write_capture_authorized is False


async def test_prerequisite_drift_blocks_confirm_and_evaluation(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        drifted = changed_prerequisite_policy(ctx)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9V_AFTER_COOLDOWN, prerequisites=drifted)
        evidence = _evaluate(
            ctx, now=P9V_AFTER_COOLDOWN, prerequisites=drifted
        )

    assert "P9V_CAPTURE_PREREQUISITE_DRIFT" in str(excinfo.value)
    assert evidence.status is BLOCKED
    assert evidence.capture_prerequisite_verified is False


async def test_policy_cannot_be_changed_after_initiate(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        shortened = p9v_policy(minimum_confirmation_delay_seconds=1)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            confirm(ctx, now=P9V_AFTER_COOLDOWN, policy=shortened)

    assert "P9V_POLICY_DRIFT" in str(excinfo.value)


async def test_operator_can_reject_before_authorization(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        reject(ctx)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)

    assert evidence.status is REJECTED
    assert evidence.dual_write_capture_authorized is False


async def test_operator_can_withdraw_before_authorization(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        withdraw(ctx)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)

    assert evidence.status is WITHDRAWN
    assert evidence.dual_write_capture_authorized is False


async def test_no_capture_execution_request_flags_are_allowed(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError) as excinfo:
            initiate(ctx, capture_started=True)

    assert "P9V_FORBIDDEN_CAPTURE_STARTED" in str(excinfo.value)
