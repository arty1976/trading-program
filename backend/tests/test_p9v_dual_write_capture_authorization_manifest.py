from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    DualWriteCaptureAuthorizationBuildError,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    DualWriteCaptureAuthorizationManifestError,
    append_dual_write_capture_authorization_action,
    read_dual_write_capture_authorization_journal,
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationActionType,
    DualWriteCaptureAuthorizationLifecycle,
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


async def test_empty_journal_replays_pending(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        state = replay_dual_write_capture_authorization_journal(ctx.journal_path)

    assert state.lifecycle is DualWriteCaptureAuthorizationLifecycle.PENDING
    assert state.action_count == 0
    assert state.capture_execution_blocked is True


async def test_append_is_idempotent_for_same_action(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        action = make_action(
            ctx, DualWriteCaptureAuthorizationActionType.INITIATE, now=P9V_NOW
        )
        append_dual_write_capture_authorization_action(ctx.journal_path, action)
        append_dual_write_capture_authorization_action(ctx.journal_path, action)
        actions = read_dual_write_capture_authorization_journal(ctx.journal_path)

    assert len(actions) == 1
    assert actions[0].action_id.startswith("DCAA-")


async def test_confirm_without_initiate_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        with pytest.raises(DualWriteCaptureAuthorizationBuildError):
            make_action(
                ctx,
                DualWriteCaptureAuthorizationActionType.CONFIRM,
                now=P9V_AFTER_COOLDOWN,
            )


async def test_chain_break_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        first = initiate(ctx)
        second = make_action(
            ctx,
            DualWriteCaptureAuthorizationActionType.CONFIRM,
            now=P9V_AFTER_COOLDOWN,
        )
        broken = second.model_copy(update={"previous_action_id": first.action_id[::-1]})

    with pytest.raises(DualWriteCaptureAuthorizationManifestError):
        append_dual_write_capture_authorization_action(ctx.journal_path, broken)


async def test_action_after_authorized_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        initiate(ctx)
        confirm(ctx, now=P9V_AFTER_COOLDOWN)
        with pytest.raises(
            (
                DualWriteCaptureAuthorizationBuildError,
                DualWriteCaptureAuthorizationManifestError,
            )
        ) as excinfo:
            append_dual_write_capture_authorization_action(
                ctx.journal_path,
                make_action(
                    ctx,
                    DualWriteCaptureAuthorizationActionType.WITHDRAW,
                    now=P9V_AFTER_COOLDOWN,
                ),
            )

    assert "P9V_ACTION_AFTER_AUTHORIZATION" in str(excinfo.value)


async def test_corrupt_jsonl_is_refused(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9v(session, tmp_path)
        ctx.journal_path.write_text(json.dumps({"bad": True}) + "\n", encoding="utf-8")

    with pytest.raises(DualWriteCaptureAuthorizationManifestError):
        read_dual_write_capture_authorization_journal(ctx.journal_path)
