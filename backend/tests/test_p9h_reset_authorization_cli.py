from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.run_factor_candidate_reset_authorization import run_cli
from backend.tests.p9e_fixtures import blocked_context, record_apply
from backend.tests.p9h_fixtures import persist_closed, reset_context


def _args(**overrides) -> Namespace:
    base = dict(
        close_apply_id=None,
        journal_path=None,
        activation_journal_path=None,
        action=None,
        operator=None,
        reason=None,
        policy_json=None,
        status=False,
        export=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await reset_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await persist_closed(session, ctx)

    @asynccontextmanager
    async def _session():
        async with p9e_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_reset_authorization.get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "database": p9e_database,
        "close_apply_id": ctx.close_apply_id,
        "journal": str(ctx.journal_path),
        "activation_journal": str(ctx.activation_journal),
    }


def _base(seeded, **overrides):
    args = dict(close_apply_id=seeded["close_apply_id"], journal_path=seeded["journal"])
    args.update(overrides)
    return _args(**args)


@pytest.mark.asyncio
async def test_cli_status_pending(seeded, capsys):
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "AUTHORIZATION_PENDING"
    assert output["observed_activation_state"] == "ROLLED_BACK"
    assert output["chain_close_verified"] is True
    assert output["reset_applied"] is False
    assert output["transition_applied"] is False


@pytest.mark.asyncio
async def test_cli_one_approval_partially(seeded, capsys):
    await run_cli(_base(seeded, action="APPROVE", operator="alice", reason="prepare new rollout"))
    capsys.readouterr()
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "AUTHORIZATION_PARTIALLY_APPROVED"
    assert output["approval_count"] == 1


@pytest.mark.asyncio
async def test_cli_two_approvals_authorize(seeded, capsys):
    for operator in ("alice", "bob"):
        code = await run_cli(
            _base(seeded, action="APPROVE", operator=operator, reason="prepare new rollout")
        )
        assert code == 0
        out = json.loads(capsys.readouterr().out.strip())
        assert out["reset_applied"] is False
        assert out["transition_applied"] is False

    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["status"] == "RESET_AUTHORIZED"
    assert output["reset_authorized"] is True
    assert output["approval_count"] == 2
    assert output["activation_binding_verified"] is True
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_reject_is_non_zero(seeded, capsys):
    await run_cli(_base(seeded, action="REJECT", operator="alice", reason="not now"))
    capsys.readouterr()
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["status"] == "AUTHORIZATION_REJECTED"


@pytest.mark.asyncio
async def test_cli_duplicate_approver_errors(seeded, capsys):
    await run_cli(_base(seeded, action="APPROVE", operator="alice", reason="ok"))
    capsys.readouterr()
    code = await run_cli(_base(seeded, action="APPROVE", operator="alice", reason="again"))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert "DUPLICATE_APPROVER" in output["reason"]


@pytest.mark.asyncio
async def test_cli_export_writes_files(seeded, tmp_path, capsys):
    for operator in ("alice", "bob"):
        await run_cli(_base(seeded, action="APPROVE", operator=operator, reason="ok"))
    capsys.readouterr()
    out_json = tmp_path / "reset.json"
    out_md = tmp_path / "reset.md"
    code = await run_cli(
        _base(
            seeded,
            status=True,
            export=True,
            activation_journal_path=seeded["activation_journal"],
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["reset_execution_blocked"] is True
    assert exported["reset_authorization"]["proposed_action"] == "RESET"
    assert "MAY NOW MANUALLY run" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_requires_activation_journal(seeded, capsys):
    code = await run_cli(_base(seeded, status=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert output["error"] == "P9H_ACTIVATION_JOURNAL_REQUIRED"


@pytest.mark.asyncio
async def test_cli_missing_close_apply(seeded, capsys):
    code = await run_cli(
        _args(
            close_apply_id="CTAE-" + "0" * 24,
            journal_path=seeded["journal"],
            status=True,
            activation_journal_path=seeded["activation_journal"],
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_cli_action_on_unclosed_chain_is_forbidden(
    monkeypatch, p9b_database, p9e_database, tmp_path, capsys
):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        await session.commit()

    @asynccontextmanager
    async def _session():
        async with p9e_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_reset_authorization.get_db_session",
        _session,
    )
    code = await run_cli(
        _args(
            close_apply_id=blocked.apply_id,
            journal_path=str(tmp_path / "reset.jsonl"),
            action="APPROVE",
            operator="alice",
            reason="should be blocked",
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 4
    assert output["error"] == "P9H_ROLLBACK_CHAIN_NOT_CLOSED"
