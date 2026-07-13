from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
    export_new_rollout_start_authorization_action_json,
    export_new_rollout_start_authorization_json,
    export_new_rollout_start_authorization_state_json,
    render_new_rollout_start_authorization_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    build_new_rollout_start_authorization_action,
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    NewRolloutStartAuthorizationJournalState,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationLifecycle,
)
from backend.portfolio.run_factor_candidate_new_rollout_start_authorization import (
    run_cli,
)
from backend.tests.p9m_fixtures import (
    P9M_NOW,
    authorization_context,
    authorize_start,
)


pytestmark = pytest.mark.asyncio


def _args(**overrides) -> Namespace:
    base = dict(
        readiness_id=None,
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
async def seeded(monkeypatch, p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)

    @asynccontextmanager
    async def _session():
        async with p9l_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_new_rollout_start_authorization.get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "readiness_id": ctx.readiness_id,
        "journal": str(ctx.journal_path),
        "activation_journal": str(ctx.activation_journal),
    }


def _base(seeded, **overrides):
    args = dict(
        readiness_id=seeded["readiness_id"],
        journal_path=seeded["journal"],
    )
    args.update(overrides)
    return _args(**args)


def _authorized(ctx):
    authorize_start(ctx)
    return evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_activation_lineage(),
        now=P9M_NOW,
    )


async def test_export_json_blocked_pins(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _authorized(ctx)
    payload = export_new_rollout_start_authorization_json(evidence)
    assert payload["rollout_start_blocked"] is True
    assert payload["arm_dry_run_apply_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["order_oms_kis_network_calls"] == 0
    assert payload["transition_applied"] is False
    assert payload["arm_dry_run_applied"] is False
    inner = payload["new_rollout_start_authorization"]
    assert inner["status"] == "NEW_ROLLOUT_START_AUTHORIZED"
    assert inner["proposed_action"] == "ARM_DRY_RUN"
    assert inner["rollout_started"] is False


async def test_export_json_is_secret_safe(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    evidence = _authorized(ctx)
    text = json.dumps(export_new_rollout_start_authorization_json(evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_action_export_json(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    action = build_new_rollout_start_authorization_action(
        ctx.stored,
        NewRolloutStartAuthorizationAction.APPROVE,
        now=P9M_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=NewRolloutStartAuthorizationJournalState(
            lifecycle=NewRolloutStartAuthorizationLifecycle.PENDING,
            action_count=0,
        ),
        live_activation_lineage=ctx.live_activation_lineage(),
    )
    payload = export_new_rollout_start_authorization_action_json(action)
    assert payload["rollout_start_blocked"] is True
    assert payload["arm_dry_run_applied"] is False
    assert (
        payload["new_rollout_start_authorization_action"]["readiness_id"]
        == ctx.readiness_id
    )


async def test_state_export_json(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    authorize_start(ctx)
    payload = export_new_rollout_start_authorization_state_json(
        replay_new_rollout_start_authorization_journal(ctx.journal_path)
    )
    assert payload["rollout_start_blocked"] is True
    assert payload["new_rollout_start_authorization_state"]["lifecycle"] == "AUTHORIZED"


async def test_markdown_states_authorization_only(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            ctx = await authorization_context(upstream, session, tmp_path)
    markdown = render_new_rollout_start_authorization_markdown(_authorized(ctx))
    assert "P9M New Rollout Start Authorization" in markdown
    assert "ARM_DRY_RUN" in markdown
    assert "does not apply that transition" in markdown
    assert "P9L readiness" in markdown
    assert "Rollout started: false" in markdown
    assert "alice" in markdown and "bob" in markdown


async def test_cli_status_pending(seeded, capsys):
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "AUTHORIZATION_PENDING"
    assert output["observed_activation_state"] == "DISABLED"
    assert output["readiness_verified"] is True
    assert output["activation_binding_verified"] is True
    assert output["transition_applied"] is False


async def test_cli_two_approvals_authorize(seeded, capsys):
    for operator in ("alice", "bob"):
        code = await run_cli(
            _base(
                seeded,
                action="APPROVE",
                operator=operator,
                reason="prepare dry run",
                activation_journal_path=seeded["activation_journal"],
            )
        )
        assert code == 0
        out = json.loads(capsys.readouterr().out.strip())
        assert out["rollout_started"] is False
        assert out["arm_dry_run_applied"] is False

    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["status"] == "NEW_ROLLOUT_START_AUTHORIZED"
    assert output["start_authorized"] is True
    assert output["approval_count"] == 2
    assert output["ranking_replacement_blocked"] is True
    assert output["order_oms_kis_network_calls"] == 0


async def test_cli_duplicate_approver_errors(seeded, capsys):
    await run_cli(
        _base(
            seeded,
            action="APPROVE",
            operator="alice",
            reason="ok",
            activation_journal_path=seeded["activation_journal"],
        )
    )
    capsys.readouterr()
    code = await run_cli(
        _base(
            seeded,
            action="APPROVE",
            operator="alice",
            reason="again",
            activation_journal_path=seeded["activation_journal"],
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert "DUPLICATE_APPROVER" in output["reason"]


async def test_cli_export_writes_files(seeded, tmp_path, capsys):
    for operator in ("alice", "bob"):
        await run_cli(
            _base(
                seeded,
                action="APPROVE",
                operator=operator,
                reason="ok",
                activation_journal_path=seeded["activation_journal"],
            )
        )
    capsys.readouterr()
    out_json = tmp_path / "start.json"
    out_md = tmp_path / "start.md"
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
    assert exported["rollout_start_blocked"] is True
    assert exported["new_rollout_start_authorization"]["proposed_action"] == "ARM_DRY_RUN"
    assert "does not apply that transition" in out_md.read_text(encoding="utf-8")


async def test_cli_status_requires_activation_journal(seeded, capsys):
    code = await run_cli(_base(seeded, status=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert output["error"] == "P9M_ACTIVATION_JOURNAL_REQUIRED"


async def test_cli_missing_readiness(seeded, capsys):
    code = await run_cli(
        _args(
            readiness_id="NRRE-" + "0" * 24,
            journal_path=seeded["journal"],
            status=True,
            activation_journal_path=seeded["activation_journal"],
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "NOT_FOUND"
