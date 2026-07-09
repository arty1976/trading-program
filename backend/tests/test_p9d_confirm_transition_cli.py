from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_confirm_authorization_export import (
    export_confirm_rollback_authorization_json,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.run_factor_candidate_confirm_transition import run_cli
from backend.tests.p9d_fixtures import (
    P9D_NOW,
    activation_transition_count,
    authorized_confirm_context,
    dispute_the_apply,
)



class _FrozenDatetime:
    """Freeze the CLI wall clock so a fixture-dated authorization stays inside its
    24h TTL regardless of the real date. The ACTIVE/EXPIRED split is covered by the
    applier unit tests, which pass an explicit ``now``."""

    @classmethod
    def now(cls, tz=None):
        return P9D_NOW if tz is None else P9D_NOW.astimezone(tz)


@pytest.fixture(autouse=True)
def _freeze_cli_clock(monkeypatch):
    import backend.portfolio.run_factor_candidate_confirm_transition as _climod
    monkeypatch.setattr(_climod, "datetime", _FrozenDatetime)

def _args(**overrides) -> Namespace:
    base = dict(
        authorization_json=None,
        activation_journal_path=None,
        authorization_journal_path=None,
        operator="alice",
        reason=None,
        apply_manifest_path=None,
        apply=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)

    @asynccontextmanager
    async def _session():
        async with p9b_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_confirm_transition.get_db_session",
        _session,
    )
    auth_path = tmp_path / "authorization.json"
    auth_path.write_text(
        json.dumps(export_confirm_rollback_authorization_json(ctx.authorization)),
        encoding="utf-8",
    )
    return {
        "ctx": ctx,
        "database": p9b_database,
        "args": _args(
            authorization_json=str(auth_path),
            activation_journal_path=str(ctx.activation_journal),
            authorization_journal_path=str(ctx.authorization_journal),
        ),
    }


@pytest.mark.asyncio
async def test_cli_preflight_does_not_touch_the_journal(seeded, capsys):
    ctx = seeded["ctx"]
    before = activation_transition_count(ctx.activation_journal)
    code = await run_cli(seeded["args"])
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "preflight"
    assert output["blocked"] is False
    assert output["confirm_candidate_still_valid"] is True
    assert output["observed_activation_state"] == "ROLLBACK_REQUESTED"
    assert output["transition_applied"] is False
    assert activation_transition_count(ctx.activation_journal) == before


@pytest.mark.asyncio
async def test_cli_preflight_blocked_for_non_approver(seeded, capsys):
    args = seeded["args"]
    args.operator = "mallory"
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["blocked"] is True
    assert output["applier_is_approver"] is False


@pytest.mark.asyncio
async def test_cli_apply_advances_the_journal_to_rolled_back(seeded, tmp_path, capsys):
    ctx = seeded["ctx"]
    before = activation_transition_count(ctx.activation_journal)
    args = seeded["args"]
    args.apply = True
    args.apply_manifest_path = str(tmp_path / "apply.jsonl")
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "apply"
    assert output["status"] == "ROLLED_BACK_APPLIED"
    assert output["transition_applied"] is True
    assert output["rollback_executed"] is False
    assert output["resulting_activation_state"] == "ROLLED_BACK"
    assert output["resulting_output_mode"] == "NONE"
    assert activation_transition_count(ctx.activation_journal) == before + 1
    state = replay_ranking_activation_journal(ctx.activation_journal)
    assert state.current_state.value == "ROLLED_BACK"
    assert state.output_mode.value == "NONE"


@pytest.mark.asyncio
async def test_cli_apply_blocked_by_p9b_dispute(seeded, capsys):
    ctx = seeded["ctx"]
    async with seeded["database"]["factory"]() as session:
        await dispute_the_apply(session, ctx, operator="bob")
    before = activation_transition_count(ctx.activation_journal)
    args = seeded["args"]
    args.apply = True
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["status"] == "CONFIRM_APPLY_BLOCKED"
    assert output["transition_applied"] is False
    assert activation_transition_count(ctx.activation_journal) == before


@pytest.mark.asyncio
async def test_cli_apply_writes_exports(seeded, tmp_path, capsys):
    out_json = tmp_path / "apply.json"
    out_md = tmp_path / "apply.md"
    args = seeded["args"]
    args.apply = True
    args.output_json = str(out_json)
    args.output_md = str(out_md)
    code = await run_cli(args)
    capsys.readouterr()
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["rollback_executed"] is False
    assert exported["rollback_execution_blocked"] is True
    assert "no system rollback" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_rejects_unauthorized_document(seeded, tmp_path, capsys):
    ctx = seeded["ctx"]
    path = tmp_path / "authorization.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["confirm_rollback_authorization"]["status"] = "AUTHORIZATION_PENDING"
    path.write_text(json.dumps(document), encoding="utf-8")
    before = activation_transition_count(ctx.activation_journal)
    args = seeded["args"]
    args.apply = True
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (3, 4)
    assert output["status"] == "ERROR"
    assert activation_transition_count(ctx.activation_journal) == before
