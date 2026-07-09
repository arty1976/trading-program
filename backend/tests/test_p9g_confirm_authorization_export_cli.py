from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_confirm_authorization_export import (
    export_confirm_rollback_authorization_json,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_contracts import (
    ConfirmAuthorizationPersistenceContractError,
    assert_confirm_authorization_active,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_export import (
    export_stored_confirm_authorization_json,
    render_stored_confirm_authorization_markdown,
)
from backend.portfolio.factor_candidate_confirm_authorization_repository import (
    ConfirmAuthorizationRepository,
)
from backend.portfolio.run_factor_candidate_confirm_authorization_persistence import (
    run_cli,
)
from backend.tests.p9g_fixtures import (
    P9G_NOW,
    authorized_context_p9g,
    record_authorization,
    withdrawn_after_evidence_context,
)


pytestmark = pytest.mark.asyncio


async def _stored(session, item):
    await record_authorization(session, item)
    await session.commit()
    return await ConfirmAuthorizationRepository(session).get_authorization(
        item.authorization_id, now=P9G_NOW
    )


async def test_active_contract_holds(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        stored = await _stored(session, item)
    assert_confirm_authorization_active(stored, now=P9G_NOW)


async def test_revoked_fails_the_active_contract(p9g_database, tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        stored = await _stored(session, item)
    with pytest.raises(ConfirmAuthorizationPersistenceContractError) as exc:
        assert_confirm_authorization_active(stored, now=P9G_NOW)
    assert "NOT_ACTIVE" in str(exc.value)


async def test_export_json_blocked_pins_and_snapshot(p9g_database, tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        stored = await _stored(session, item)
    payload = export_stored_confirm_authorization_json(stored)
    block = payload["confirm_authorization_persistence"]
    assert block["ranking_replacement_blocked"] is True
    assert block["rollback_execution_blocked"] is True
    assert block["transition_applied"] is False
    assert block["rollback_executed"] is False
    assert block["evidence_status"] == "AUTHORIZATION_REVOKED"
    snapshot = block["snapshot"]
    assert snapshot["evidence_action_count"] == 2
    assert snapshot["total_action_count"] == 3
    assert snapshot["revoked_after_evidence"] is True
    assert snapshot["revoking_action"] == "WITHDRAW"
    assert [a["post_evidence"] for a in block["authorization_actions"]] == [
        False,
        False,
        True,
    ]
    assert [t["action"] for t in block["activation_lineage"]] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
    ]


async def test_export_json_is_secret_safe(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        stored = await _stored(session, item)
    text = json.dumps(export_stored_confirm_authorization_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_shows_snapshot_and_no_execution(p9g_database, tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        stored = await _stored(session, item)
    markdown = render_stored_confirm_authorization_markdown(stored)
    assert "P9G Rollback Authorization Persistence Review" in markdown
    assert "Snapshot position" in markdown
    assert "Revoked by **WITHDRAW** from" in markdown
    assert "P8Z authorization journal" in markdown
    assert "P8U transition lineage" in markdown
    assert "never executes a system rollback" in markdown
    assert "Transition applied: false" in markdown


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        journal_path=None,
        activation_journal_path=None,
        status=None,
        export=None,
        revoked=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def cli_db(monkeypatch, p9g_database):
    @asynccontextmanager
    async def _session():
        async with p9g_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_confirm_authorization_persistence."
        "get_db_session",
        _session,
    )
    return p9g_database


def _record_args(tmp_path, item):
    path = tmp_path / "authorization.json"
    path.write_text(
        json.dumps(export_confirm_rollback_authorization_json(item.evidence)),
        encoding="utf-8",
    )
    return _args(
        record=str(path),
        journal_path=str(item.ctx.authorization_journal),
        activation_journal_path=str(item.ctx.activation_journal),
    )


async def test_cli_record(cli_db, tmp_path, capsys):
    item = authorized_context_p9g(tmp_path)
    code = await run_cli(_record_args(tmp_path, item))
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True
    assert output["action_row_count"] == 2
    assert output["activation_lineage_row_count"] == 3
    assert output["evidence_action_count"] == 2
    assert output["rollback_executed"] is False


async def test_cli_record_requires_both_journals(cli_db, tmp_path, capsys):
    item = authorized_context_p9g(tmp_path)
    args = _record_args(tmp_path, item)
    args.activation_journal_path = None
    code = await run_cli(args)
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["error"] == "P9G_BOTH_JOURNALS_REQUIRED"


async def test_cli_status_active(cli_db, tmp_path, capsys):
    item = authorized_context_p9g(tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(status=item.authorization_id))
    output = json.loads(capsys.readouterr().out.strip())
    # The CLI evaluates against the real clock; whether a fixture-dated grant is
    # still inside its 24h TTL is not deterministic here, so accept ACTIVE or the
    # time-derived EXPIRED. The ACTIVE/EXPIRED split is covered deterministically
    # in the repository and models tests, which pass an explicit ``now``.
    assert code in (0, 1)
    assert output["evidence_status"] in ("AUTHORIZATION_ACTIVE", "AUTHORIZATION_EXPIRED")
    assert output["revoked_after_evidence"] is False
    assert output["transition_applied"] is False
    assert output["ranking_replacement_blocked"] is True


async def test_cli_status_revoked_is_non_zero(cli_db, tmp_path, capsys):
    item = withdrawn_after_evidence_context(tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(status=item.authorization_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "AUTHORIZATION_REVOKED"
    assert output["revoked_after_evidence"] is True
    assert output["revoking_action"] == "WITHDRAW"
    assert output["revoking_operator_name"] == "carol"
    assert output["post_evidence_action_count"] == 1


async def test_cli_revoked_audit_listing(cli_db, tmp_path, capsys):
    item = withdrawn_after_evidence_context(tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(revoked=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1  # a revocation exists
    assert output["count"] == 1
    assert output["authorizations"][0]["revoking_action"] == "WITHDRAW"


async def test_cli_revoked_listing_empty(cli_db, tmp_path, capsys):
    item = authorized_context_p9g(tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(revoked=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["count"] == 0


async def test_cli_export_writes_files(cli_db, tmp_path, capsys):
    item = withdrawn_after_evidence_context(tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=item.authorization_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 1
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    block = exported["confirm_authorization_persistence"]
    assert block["rollback_execution_blocked"] is True
    assert block["snapshot"]["revoked_after_evidence"] is True
    assert "never executes a system rollback" in out_md.read_text(encoding="utf-8")


async def test_cli_status_not_found(cli_db, capsys):
    code = await run_cli(_args(status="CFAE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
