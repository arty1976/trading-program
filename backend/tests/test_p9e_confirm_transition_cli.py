from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_confirm_transition_export import (
    export_confirm_transition_apply_json,
)
from backend.portfolio.run_factor_candidate_confirm_transition_review import run_cli
from backend.tests.p9e_fixtures import blocked_context, closed_context


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        activation_journal_path=None,
        authorization_journal_path=None,
        review_json=None,
        review_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def cli_db(monkeypatch, p9e_database):
    @asynccontextmanager
    async def _session():
        async with p9e_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_confirm_transition_review.get_db_session",
        _session,
    )
    return p9e_database


def _write_evidence(tmp_path, closed):
    path = tmp_path / "apply.json"
    path.write_text(
        json.dumps(export_confirm_transition_apply_json(closed.evidence)), encoding="utf-8"
    )
    return path


def _record_args(tmp_path, closed):
    return _args(
        record=str(_write_evidence(tmp_path, closed)),
        activation_journal_path=str(closed.ctx.activation_journal),
        authorization_journal_path=str(closed.ctx.authorization_journal),
    )


@pytest.mark.asyncio
async def test_cli_record_closed(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    code = await run_cli(_record_args(tmp_path, closed))
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True
    assert output["transition_lineage_row_count"] == 4
    assert output["authorization_lineage_row_count"] == 2
    assert output["rollback_executed"] is False


@pytest.mark.asyncio
async def test_cli_record_requires_both_journals(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    code = await run_cli(_args(record=str(_write_evidence(tmp_path, closed))))
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["error"] == "P9E_BOTH_JOURNALS_REQUIRED"


@pytest.mark.asyncio
async def test_cli_status_closed(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    await run_cli(_record_args(tmp_path, closed))
    capsys.readouterr()
    code = await run_cli(_args(status=closed.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "ROLLBACK_CHAIN_CLOSED"
    assert output["carry_through_complete"] is True
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_ack_keeps_closed(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    await run_cli(_record_args(tmp_path, closed))
    capsys.readouterr()
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": closed.apply_id,
                "operator_name": "alice",
                "decision": "ACK",
                "reason": "seen the close",
            }
        ),
        encoding="utf-8",
    )
    code = await run_cli(_args(review_json=str(review_path)))
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["decision"] == "ACK"

    code = await run_cli(_args(status=closed.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "ROLLBACK_CHAIN_CLOSED"
    assert output["acknowledged"] is True


@pytest.mark.asyncio
async def test_cli_dispute_is_non_zero(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    await run_cli(_record_args(tmp_path, closed))
    capsys.readouterr()
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": closed.apply_id,
                "operator_name": "bob",
                "decision": "DISPUTE",
                "reason": "should not have closed",
            }
        ),
        encoding="utf-8",
    )
    await run_cli(_args(review_json=str(review_path)))
    capsys.readouterr()
    code = await run_cli(_args(status=closed.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "CLOSE_DISPUTED"


@pytest.mark.asyncio
async def test_cli_record_blocked_apply(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    code = await run_cli(_record_args(tmp_path, blocked))
    assert code == 0
    capsys.readouterr()
    code = await run_cli(_args(status=blocked.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "CLOSE_BLOCKED"
    assert output["transition_applied"] is False


@pytest.mark.asyncio
async def test_cli_export_writes_files(cli_db, p9b_database, tmp_path, capsys):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    await run_cli(_record_args(tmp_path, closed))
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=closed.apply_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    block = exported["confirm_transition_persistence"]
    assert block["rollback_execution_blocked"] is True
    assert block["rollback_chain"]["summary_id"].startswith("CDMS-")
    assert "never executes a system rollback" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_not_found(cli_db, capsys):
    code = await run_cli(_args(status="CTAE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
