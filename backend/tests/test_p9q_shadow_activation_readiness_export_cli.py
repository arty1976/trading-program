from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_shadow_activation_readiness_export import (
    export_stored_shadow_activation_readiness_json,
    render_stored_shadow_activation_readiness_markdown,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)
from backend.portfolio.run_factor_candidate_shadow_activation_readiness import run_cli
from backend.tests.p9q_fixtures import (
    P9Q_NOW,
    clean_context_p9q,
    post_apply_withdraw_context_p9q,
    record_shadow_readiness_p9q,
)


pytestmark = pytest.mark.asyncio


async def _stored(session, ctx):
    _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
    await session.commit()
    return await ShadowActivationReadinessRepository(
        session
    ).get_shadow_activation_readiness(
        evidence.readiness_id,
        now=P9Q_NOW,
        live_activation_lineage=ctx.live_lineage,
    )


async def test_export_json_is_secret_safe_and_non_authorizing(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        stored = await _stored(session, ctx)
    payload = export_stored_shadow_activation_readiness_json(stored)
    text = json.dumps(payload).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text
    block = payload["shadow_activation_readiness"]
    assert block["proposed_transition"]["action"] == "ACTIVATE_SHADOW"
    assert block["safety"]["activate_shadow_applied"] is False
    assert block["safety"]["shadow_activated"] is False
    assert "not authorization" in block["note"]


async def test_markdown_states_not_authorization(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        stored = await _stored(session, ctx)
    markdown = render_stored_shadow_activation_readiness_markdown(stored)
    assert "P9Q Shadow Activation Readiness Gate" in markdown
    assert "ACTIVATE_SHADOW applied: false" in markdown
    assert "not authorization to activate shadow mode" in markdown


def _args(command: str, **overrides) -> Namespace:
    base = dict(
        command=command,
        apply_id=None,
        readiness_id=None,
        activation_journal_path=None,
        current_source_gate_json=None,
        decision=None,
        operator=None,
        reason=None,
        output_json=None,
        output_md=None,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def cli_db(monkeypatch, p9q_database):
    @asynccontextmanager
    async def _session():
        async with p9q_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_shadow_activation_readiness."
        "get_db_session",
        _session,
    )
    return p9q_database


async def test_cli_record_and_status(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        await session.commit()
    code = await run_cli(
        _args(
            "record",
            apply_id=ctx.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    readiness_id = output["readiness_id"]
    code = await run_cli(
        _args(
            "status",
            readiness_id=readiness_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    status = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert status["derived_status"] == "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert status["activate_shadow_applied"] is False


async def test_cli_review_dispute(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        await session.commit()
    await run_cli(
        _args(
            "record",
            apply_id=ctx.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    readiness_id = json.loads(capsys.readouterr().out.strip())["readiness_id"]
    code = await run_cli(
        _args(
            "review",
            readiness_id=readiness_id,
            decision="DISPUTE",
            operator="risk",
            reason="pause",
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    assert code == 1
    capsys.readouterr()
    code = await run_cli(
        _args(
            "status",
            readiness_id=readiness_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    status = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert status["derived_status"] == "SHADOW_ACTIVATION_READINESS_DISPUTED"


async def test_cli_export_writes_files(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        ctx = await post_apply_withdraw_context_p9q(session, tmp_path)
        await session.commit()
    await run_cli(
        _args(
            "record",
            apply_id=ctx.apply_id,
            activation_journal_path=str(ctx.activation_journal),
        )
    )
    readiness_id = json.loads(capsys.readouterr().out.strip())["readiness_id"]
    out_json = tmp_path / "p9q.json"
    out_md = tmp_path / "p9q.md"
    code = await run_cli(
        _args(
            "export",
            readiness_id=readiness_id,
            activation_journal_path=str(ctx.activation_journal),
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["derived_status"] == "SHADOW_ACTIVATION_READINESS_DISPUTED"
    assert json.loads(out_json.read_text(encoding="utf-8"))[
        "shadow_activation_readiness"
    ]["p9p"]["authorization_revoked_after_apply"] is True
    assert "not authorization" in out_md.read_text(encoding="utf-8")
