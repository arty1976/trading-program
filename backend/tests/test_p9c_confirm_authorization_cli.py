from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_rollback_transition_persistence_review import (
    submit_rollback_transition_review,
)
from backend.portfolio.run_factor_candidate_confirm_authorization import run_cli
from backend.tests.p9b_fixtures import P9B_NOW, applied_context, record_apply


def _args(**overrides) -> Namespace:
    base = dict(
        apply_id=None,
        candidate_id=None,
        journal_path=None,
        activation_journal_path=None,
        action=None,
        operator=None,
        reason=None,
        policy_json=None,
        status=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9b_database, tmp_path):
    """A P9B CONFIRM_ROLLBACK_CANDIDATE in the DB plus its live P8U journal."""
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await submit_rollback_transition_review(
            session,
            applied.apply_id,
            operator_name="alice",
            decision="CONFIRM",
            reason="rollback request looks right",
            now=P9B_NOW,
        )
        await session.commit()

    @asynccontextmanager
    async def _session():
        async with p9b_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_confirm_authorization.get_db_session",
        _session,
    )
    return {
        "apply_id": applied.apply_id,
        "activation_journal": str(applied.ctx.activation_journal),
        "journal": str(tmp_path / "confirm-authorization.jsonl"),
    }


def _base(seeded, **overrides):
    args = dict(apply_id=seeded["apply_id"], journal_path=seeded["journal"])
    args.update(overrides)
    return _args(**args)


@pytest.mark.asyncio
async def test_cli_status_pending_before_approvals(seeded, capsys):
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "AUTHORIZATION_PENDING"
    assert output["activation_state"] == "ROLLBACK_REQUESTED"
    assert output["transition_applied"] is False
    assert output["rollback_executed"] is False


@pytest.mark.asyncio
async def test_cli_two_approvals_authorize(seeded, capsys):
    for operator in ("alice", "bob"):
        code = await run_cli(
            _base(seeded, action="APPROVE", operator=operator, reason="confirm the rollback")
        )
        assert code == 0
        assert json.loads(capsys.readouterr().out.strip())["rollback_executed"] is False

    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["status"] == "CONFIRM_ROLLBACK_AUTHORIZED"
    assert output["approval_count"] == 2
    assert output["activation_binding_verified"] is True
    assert output["transition_applied"] is False
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_reject_is_non_zero(seeded, capsys):
    await run_cli(_base(seeded, action="REJECT", operator="alice", reason="do not confirm"))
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
    out_json = tmp_path / "auth.json"
    out_md = tmp_path / "auth.md"
    code = await run_cli(
        _base(
            seeded,
            status=True,
            activation_journal_path=seeded["activation_journal"],
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["rollback_execution_blocked"] is True
    assert exported["rollback_executed"] is False
    assert "MAY NOW MANUALLY run" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_requires_activation_journal(seeded, capsys):
    code = await run_cli(_base(seeded, status=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert output["error"] == "P9C_ACTIVATION_JOURNAL_REQUIRED"


@pytest.mark.asyncio
async def test_cli_missing_apply_errors(seeded, capsys):
    code = await run_cli(
        _args(
            apply_id="RTAE-" + "0" * 24,
            journal_path=seeded["journal"],
            status=True,
            activation_journal_path=seeded["activation_journal"],
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert "P9C_APPLY_NOT_FOUND" in output["reason"]


@pytest.mark.asyncio
async def test_cli_rejects_unconfirmed_apply(monkeypatch, p9b_database, tmp_path, capsys):
    """An apply with no CONFIRM review has no CRCC and must not enter P9C."""
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.commit()

    @asynccontextmanager
    async def _session():
        async with p9b_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_confirm_authorization.get_db_session",
        _session,
    )
    code = await run_cli(
        _args(
            apply_id=applied.apply_id,
            journal_path=str(tmp_path / "auth.jsonl"),
            status=True,
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (3, 4)
    assert "CONFIRM_NOT_READY" in output["reason"]
