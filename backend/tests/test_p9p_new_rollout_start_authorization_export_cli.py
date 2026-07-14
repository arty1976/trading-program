from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
    export_new_rollout_start_authorization_json,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_contracts import (
    NewRolloutStartAuthorizationPersistenceContractError,
    assert_new_rollout_start_authorization_active,
    assert_new_rollout_start_authorization_valid_at_apply,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_export import (
    export_stored_new_rollout_start_authorization_json,
    render_stored_new_rollout_start_authorization_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.run_factor_candidate_new_rollout_start_authorization_persistence import (
    run_cli,
)
from backend.tests.p9p_fixtures import (
    P9P_NOW,
    authorized_context_p9p,
    consumed_context_p9p,
    record_authorization_p9p,
    withdrawn_after_evidence_context_p9p,
)


pytestmark = pytest.mark.asyncio


async def _stored(session, item):
    await record_authorization_p9p(session, item)
    await session.commit()
    return await NewRolloutStartAuthorizationRepository(session).get_authorization(
        item.authorization_id, now=P9P_NOW
    )


async def test_active_contract_holds(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    assert_new_rollout_start_authorization_active(stored, now=P9P_NOW)


async def test_revoked_fails_the_active_contract(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    with pytest.raises(NewRolloutStartAuthorizationPersistenceContractError) as exc:
        assert_new_rollout_start_authorization_active(stored, now=P9P_NOW)
    assert "NOT_ACTIVE" in str(exc.value)


async def test_valid_at_apply_contract_holds_for_consumed(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await consumed_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    assert_new_rollout_start_authorization_valid_at_apply(stored)


async def test_export_json_pins_no_apply_and_consumption(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await consumed_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    payload = export_stored_new_rollout_start_authorization_json(stored)
    block = payload["new_rollout_start_authorization_persistence"]
    assert block["schema_version"] == "p9p.v1"
    assert block["source_evidence_schema_version"] == "p9m.v1"
    assert block["transition_applied"] is False
    assert block["arm_dry_run_applied"] is False
    assert block["dry_run_armed"] is False
    assert block["ranking_replacement_blocked"] is True
    assert block["order_oms_kis_network_calls"] == 0
    assert block["consumption"]["consumed_by_arm_dry_run_apply"] is True
    assert block["consumption"]["authorization_valid_at_apply"] is True
    assert block["snapshot"]["snapshot_prefix_length"] == 2
    assert [row["post_evidence"] for row in block["authorization_actions"]] == [
        False,
        False,
    ]
    assert [row["action"] for row in block["authorization_time_activation_lineage"]][
        -1
    ] == "RESET"


async def test_export_json_is_secret_safe(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    text = json.dumps(export_stored_new_rollout_start_authorization_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_shows_snapshot_consumption_and_no_execution(
    p9p_database, tmp_path
):
    async with p9p_database["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
        stored = await _stored(session, item)
    markdown = render_stored_new_rollout_start_authorization_markdown(stored)
    assert "P9P New Rollout Start Authorization Persistence Review" in markdown
    assert "Snapshot Position" in markdown
    assert "P9M NSAA Authorization Journal" in markdown
    assert "Authorization-Time P8U Lineage" in markdown
    assert "P9N/P9O Consumption" in markdown
    assert "does not apply ARM_DRY_RUN" in markdown
    assert "Transition applied by P9P: false" in markdown


def _args(**overrides) -> Namespace:
    base = dict(
        command=None,
        evidence=None,
        authorization_id=None,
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
async def cli_db(monkeypatch, p9p_database):
    @asynccontextmanager
    async def _session():
        async with p9p_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_new_rollout_start_authorization_persistence."
        "get_db_session",
        _session,
    )
    return p9p_database


def _record_args(tmp_path, item):
    path = tmp_path / "new-rollout-start-authorization.json"
    path.write_text(
        json.dumps(export_new_rollout_start_authorization_json(item.evidence)),
        encoding="utf-8",
    )
    return _args(
        record=str(path),
        journal_path=str(item.authorization_journal),
        activation_journal_path=str(item.activation_journal),
    )


async def test_cli_record(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await session.commit()
    code = await run_cli(_record_args(tmp_path, item))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["stored"] is True
    assert output["action_row_count"] == 2
    assert output["snapshot_prefix_length"] == 2
    assert output["transition_applied"] is False
    assert output["dry_run_armed"] is False


async def test_cli_record_requires_both_journals(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await session.commit()
    args = _record_args(tmp_path, item)
    args.activation_journal_path = None
    code = await run_cli(args)
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["error"] == (
        "P9P_BOTH_JOURNALS_REQUIRED"
    )


async def test_cli_status_active_or_expired(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await session.commit()
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(status=item.authorization_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (0, 1)
    assert output["evidence_status"] in ("AUTHORIZATION_ACTIVE", "AUTHORIZATION_EXPIRED")
    assert output["revoked_after_evidence"] is False
    assert output["transition_applied"] is False
    assert output["ranking_replacement_blocked"] is True


async def test_cli_status_consumed_returns_zero(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await consumed_context_p9p(session, tmp_path)
        await session.commit()
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(status=item.authorization_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["consumed_by_arm_dry_run_apply"] is True
    assert output["authorization_valid_at_apply"] is True


async def test_cli_revoked_audit_listing(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
        await session.commit()
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(revoked=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["count"] == 1
    assert output["authorizations"][0]["revoking_action"] == "WITHDRAW"


async def test_cli_export_writes_files(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
        await session.commit()
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=item.authorization_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 1
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    block = exported["new_rollout_start_authorization_persistence"]
    assert block["arm_dry_run_apply_blocked"] is True
    assert block["snapshot"]["revoked_after_evidence"] is True
    assert "does not apply ARM_DRY_RUN" in out_md.read_text(encoding="utf-8")


async def test_cli_status_not_found(cli_db, capsys):
    code = await run_cli(_args(status="NSAE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
