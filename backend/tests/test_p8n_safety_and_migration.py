from __future__ import annotations

import socket
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.tests.p8n_fixtures import (
    P8M_NOW,
    hook_config,
    make_active_adoption,
    p5c_candidates,
)


@pytest.mark.asyncio
async def test_shadow_path_makes_zero_network_or_submit_calls(
    p8m_database, monkeypatch
):
    def _network_forbidden(*_args, **_kwargs):
        raise AssertionError("network call attempted")

    monkeypatch.setattr(socket, "create_connection", _network_forbidden)
    async with p8m_database["factory"]() as session:
        await make_active_adoption(session)
        result = await run_p5c_candidate_shadow_validation(
            hook_config(apply_active_adoption=True),
            p5c_candidates(),
            session=session,
            now=P8M_NOW,
        )
    evidence = result.evidence
    assert evidence.network_calls == 0
    assert evidence.submitted is False
    assert evidence.oms_submit_attempted is False
    assert evidence.order_submission_allowed is False


def test_p8n_adds_no_named_migration_and_project_head_is_p9p_033():
    config = Config("db/alembic.ini")
    script = ScriptDirectory.from_config(config)
    assert (
        script.get_current_head()
        == "033_new_rollout_start_authorization_persistence_review"
    )
    assert not list(Path("db/versions").glob("*p8n*"))
