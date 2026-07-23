from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_authorization_contracts import (
    DualWriteCaptureAuthorizationContractError,
    assert_dual_write_capture_authorization_action_safe,
    assert_dual_write_capture_authorization_safe,
    assert_dual_write_capture_authorized,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationActionType,
)
from backend.tests.p9v_fixtures import (
    P9V_AFTER_COOLDOWN,
    P9V_NOW,
    clean_context_p9v,
    confirm,
    initiate,
    make_action,
)


pytestmark = pytest.mark.asyncio


def _evaluate(ctx, *, now=P9V_NOW):
    return evaluate_dual_write_capture_authorization(
        ctx.stored,
        journal_state=replay_dual_write_capture_authorization_journal(
            ctx.journal_path
        ),
        prerequisites=ctx.prerequisites,
        now=now,
        policy=ctx.policy,
    )


async def test_action_contract_accepts_no_capture_journal_row(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        action = make_action(
            ctx, DualWriteCaptureAuthorizationActionType.INITIATE, now=P9V_NOW
        )

    assert_dual_write_capture_authorization_action_safe(action)
    assert action.dual_write_capture_authorized is False
    assert action.network_calls == 0
    assert action.p8v_called is False
    assert action.p8w_called is False


async def test_authorized_contract_accepts_two_step_evidence(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AFTER_COOLDOWN)
        evidence = _evaluate(ctx, now=P9V_AFTER_COOLDOWN)

    assert_dual_write_capture_authorization_safe(evidence)
    assert_dual_write_capture_authorized(evidence) is None
    assert evidence.dual_write_capture_authorized is True
    assert evidence.p8v_called is False
    assert evidence.p8w_called is False
    assert evidence.order_endpoint_called is False


async def test_authorized_contract_rejects_pending_evidence(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        evidence = _evaluate(ctx)

    with pytest.raises(DualWriteCaptureAuthorizationContractError):
        assert_dual_write_capture_authorized(evidence)


async def test_contract_rejects_tampered_safety_flag(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        action = make_action(
            ctx, DualWriteCaptureAuthorizationActionType.INITIATE, now=P9V_NOW
        )
        tampered = action.model_copy(update={"p8v_called": True})

    with pytest.raises(DualWriteCaptureAuthorizationContractError):
        assert_dual_write_capture_authorization_action_safe(tampered)
