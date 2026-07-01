from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_paper_promotion_review as cli
from backend.tests.p7h_fixtures import store_source


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p7h_database):
    @asynccontextmanager
    async def _session():
        async with p7h_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p7h_database


async def _stored_run_id(database):
    async with database["factory"]() as session:
        _, run = await store_source(session)
        await session.commit()
    return run.paper_run_id


@pytest.mark.asyncio
async def test_cli_status_review_promote_and_export(cli_database, tmp_path, capsys):
    paper_run_id = await _stored_run_id(cli_database)
    assert await cli.run_cli(_args("--status", "--paper-run-id", paper_run_id)) == 2
    assert json.loads(capsys.readouterr().out)["readiness_status"] == "NOT_READY"

    assert await cli.run_cli(
        _args(
            "--review",
            "--paper-run-id", paper_run_id,
            "--operator", "alice",
            "--decision", "APPROVED",
            "--reason", "completed and reconciled",
        )
    ) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "READY"

    assert await cli.run_cli(_args("--promote", "--paper-run-id", paper_run_id)) == 0
    promoted = json.loads(capsys.readouterr().out)
    assert promoted["stored"] is True
    assert promoted["submitted"] is False

    output = tmp_path / "promotion.md"
    assert await cli.run_cli(
        _args(
            "--export",
            "--paper-run-id", paper_run_id,
            "--format", "md",
            "--output", str(output),
        )
    ) == 0
    assert "Readiness: **READY**" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_rejected_review_and_fail_promotion(cli_database, capsys):
    paper_run_id = await _stored_run_id(cli_database)
    assert await cli.run_cli(
        _args(
            "--review",
            "--paper-run-id", paper_run_id,
            "--operator", "bob",
            "--decision", "REJECTED",
            "--reason", "operator rejected promotion",
        )
    ) == 1
    capsys.readouterr()
    assert await cli.run_cli(_args("--promote", "--paper-run-id", paper_run_id)) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


@pytest.mark.asyncio
async def test_cli_missing_run_is_invalid(cli_database, capsys):
    code = await cli.run_cli(
        _args("--status", "--paper-run-id", "VPR-" + "f" * 24)
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
