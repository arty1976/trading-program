from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_new_rollout_readiness_export import (
    export_stored_new_rollout_readiness_json,
    render_stored_new_rollout_readiness_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.run_factor_candidate_new_rollout_readiness import run_cli
from backend.tests.p9l_fixtures import (
    P9L_NOW,
    persist_sources,
    readiness_context,
    record_readiness,
)


pytestmark = pytest.mark.asyncio


async def _stored(session, ctx):
    _, evidence = await record_readiness(session, ctx)
    await session.commit()
    return await NewRolloutReadinessRepository(session).get_readiness(
        evidence.readiness_id, now=P9L_NOW
    )


async def test_export_json_pins_no_execution(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        stored = await _stored(session, ctx)
    block = export_stored_new_rollout_readiness_json(stored)["new_rollout_cycle_readiness"]
    assert block["schema_version"] == "p9l.v1"
    assert block["new_rollout_started"] is False
    assert block["transition_applied"] is False
    assert block["dry_run_armed"] is False
    assert block["shadow_activated"] is False
    assert block["ranking_replacement_blocked"] is True
    assert block["order_oms_kis_network_calls"] == 0
    assert block["derived_status"] == "NEW_ROLLOUT_READY_CANDIDATE"
    assert len(block["lineage"]) == 12


async def test_export_json_is_secret_safe(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        stored = await _stored(session, ctx)
    text = json.dumps(export_stored_new_rollout_readiness_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_states_not_authorization(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        stored = await _stored(session, ctx)
    markdown = render_stored_new_rollout_readiness_markdown(stored)
    assert "P9L New Rollout Cycle Readiness Gate" in markdown
    assert "not authorization to ARM_DRY_RUN" in markdown
    assert "New rollout started: false" in markdown
    assert "Source lineage" in markdown


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        activation_journal_path=None,
        status=None,
        export=None,
        review=None,
        decision=None,
        operator=None,
        reason=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def cli_db(monkeypatch, p9l_database):
    @asynccontextmanager
    async def _session():
        async with p9l_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_new_rollout_readiness.get_db_session",
        _session,
    )
    return p9l_database


async def _seed_sources(cli_db, ctx):
    async with cli_db["factory"]() as session:
        await persist_sources(session, ctx)
        await session.commit()


async def test_cli_record_status_review(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    await _seed_sources(cli_db, ctx)

    code = await run_cli(
        _args(
            record=ctx.rste.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    assert code == 0
    record_out = json.loads(capsys.readouterr().out.strip())
    assert record_out["stored"] is True
    assert record_out["new_rollout_started"] is False
    readiness_id = record_out["readiness_id"]

    code = await run_cli(
        _args(
            status=readiness_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    status_out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert status_out["derived_status"] == "NEW_ROLLOUT_READY_CANDIDATE"
    assert status_out["order_oms_kis_network_calls"] == 0

    code = await run_cli(
        _args(
            review=readiness_id,
            decision="DISPUTE",
            operator="carol",
            reason="hold the next rollout",
        )
    )
    review_out = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert review_out["decision"] == "DISPUTE"

    code = await run_cli(_args(status=readiness_id))
    after = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert after["derived_status"] == "NEW_ROLLOUT_READINESS_DISPUTED"


async def test_cli_record_missing_source_not_found(
    cli_db, p9b_database, tmp_path, capsys
):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    # Do not seed the sources: the P9J RESET apply row is absent.
    code = await run_cli(
        _args(
            record=ctx.rste.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert out["status"] == "NOT_FOUND"
    assert out["missing_source"] == "P9J_RESET_APPLY"


async def test_cli_status_not_found(cli_db, capsys):
    code = await run_cli(_args(status="NRRE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"


async def test_cli_export_writes_files(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    await _seed_sources(cli_db, ctx)
    await run_cli(
        _args(
            record=ctx.rste.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    readiness_id = json.loads(capsys.readouterr().out.strip())["readiness_id"]
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=readiness_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 0
    block = json.loads(out_json.read_text(encoding="utf-8"))[
        "new_rollout_cycle_readiness"
    ]
    assert block["new_rollout_ready_candidate"] is True
    assert "not authorization to ARM_DRY_RUN" in out_md.read_text(encoding="utf-8")
