from __future__ import annotations

import inspect
import socket
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    NewRolloutStartAuthorizationContractError,
    assert_new_rollout_start_authorization_safe,
    assert_new_rollout_start_authorized,
    readiness_source_from_stored,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationStatus as Status,
)
from backend.tests.p9m_fixtures import (
    P9M_NOW,
    authorization_context,
    authorize_start,
    blocked_authorization_context,
)


pytestmark = pytest.mark.asyncio


def _authorized_evidence(ctx):
    authorize_start(ctx)
    return evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )


async def test_clean_p9l_ready_candidate_is_accepted(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = readiness_source_from_stored(ctx.stored)
    assert evidence.readiness_id == ctx.readiness_id


async def test_blocked_p9l_source_is_rejected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await blocked_authorization_context(upstream, session, tmp_path)
    with pytest.raises(NewRolloutStartAuthorizationContractError) as exc:
        readiness_source_from_stored(ctx.stored)
    assert "READINESS_NOT_READY" in str(exc.value)


async def test_authorized_evidence_passes_downstream_contract(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    assert_new_rollout_start_authorized(_authorized_evidence(ctx))


async def test_pending_evidence_fails_downstream_contract(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )
    with pytest.raises(NewRolloutStartAuthorizationContractError) as exc:
        assert_new_rollout_start_authorized(evidence)
    assert "NOT_AUTHORIZED" in str(exc.value)


async def test_unsafe_flag_rejected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _authorized_evidence(ctx)
    payload = evidence.model_dump(mode="python")
    payload["kis_path_allowed"] = True
    with pytest.raises(Exception):
        type(evidence).model_validate(payload)


async def test_no_execution_paths_in_authorized_evidence(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _authorized_evidence(ctx)
    assert_new_rollout_start_authorization_safe(evidence)
    assert evidence.status is Status.NEW_ROLLOUT_START_AUTHORIZED
    assert evidence.network_calls == 0
    assert evidence.rollout_started is False
    assert evidence.transition_applied is False
    assert evidence.arm_dry_run_applied is False
    assert evidence.dry_run_armed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.order_intent_allowed is False
    assert evidence.oms_submit_allowed is False
    assert evidence.broker_order_allowed is False
    assert evidence.kis_path_allowed is False


async def test_gate_makes_zero_network_calls(
    p9b_database, p9l_database, tmp_path, monkeypatch
):
    def _forbidden(*_args, **_kwargs):
        raise AssertionError("network call attempted")

    monkeypatch.setattr(socket, "create_connection", _forbidden)
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _authorized_evidence(ctx)
    assert evidence.network_calls == 0


async def test_no_p8u_machine_or_order_symbols_in_modules():
    import backend.portfolio.factor_candidate_new_rollout_start_authorization_gate as gate
    import backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest as manifest

    for module in (gate, manifest):
        source = inspect.getsource(module)
        for banned in (
            "append_ranking_activation_transition",
            "build_ranking_activation_transition",
            "submit_order",
            "place_order",
            "hashkey",
            "OMSClient",
            "KISClient",
        ):
            assert banned not in source


async def test_p9m_adds_no_migration_and_project_head_is_p9p_033():
    config = Config("db/alembic.ini")
    config.set_main_option("path_separator", "os")
    script = ScriptDirectory.from_config(config)
    assert (
        script.get_current_head()
        == "033_new_rollout_start_authorization_persistence_review"
    )
    assert not list(Path("db/versions").glob("*p9m*"))
