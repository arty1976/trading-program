from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_order_batch_review as cli
from backend.tests.p7e_fixtures import direct_batch


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p7e_database):
    @asynccontextmanager
    async def _session():
        async with p7e_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p7e_database


@pytest.mark.asyncio
async def test_cli_record_status_review_replay_export(cli_database, tmp_path, capsys):
    batch = direct_batch()
    source = tmp_path / "batch.json"
    source.write_text(json.dumps(batch.model_dump(mode="json")), encoding="utf-8")

    assert await cli.run_cli(
        _args("--record-batch", "--batch-json", str(source), "--json")
    ) == 0
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["submitted"] is False
    assert recorded["oms_submit_attempted"] is False

    assert await cli.run_cli(
        _args("--status", "--batch-id", batch.batch_id, "--json")
    ) == 2
    assert json.loads(capsys.readouterr().out)["readiness_outcome"] == "NOT_READY"

    assert await cli.run_cli(
        _args(
            "--review", "--batch-id", batch.batch_id,
            "--operator", "alice", "--decision", "APPROVED",
            "--reason", "review only", "--json",
        )
    ) == 0
    capsys.readouterr()

    assert await cli.run_cli(
        _args("--status", "--batch-id", batch.batch_id, "--json")
    ) == 2
    assert json.loads(capsys.readouterr().out)["readiness_outcome"] == "REVIEW_ONLY"

    assert await cli.run_cli(
        _args("--replay-audit", "--batch-id", batch.batch_id, "--json")
    ) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "PASS"

    output = tmp_path / "audit.md"
    assert await cli.run_cli(
        _args(
            "--export", "--batch-id", batch.batch_id,
            "--format", "md", "--output", str(output),
        )
    ) == 0
    assert "P7E readiness: **REVIEW_ONLY**" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_rejected_review_exit_one(cli_database, tmp_path, capsys):
    batch = direct_batch()
    source = tmp_path / "batch.json"
    source.write_text(json.dumps(batch.model_dump(mode="json")), encoding="utf-8")
    assert await cli.run_cli(_args("--record", "--batch-json", str(source))) == 0
    capsys.readouterr()
    code = await cli.run_cli(
        _args(
            "--review", "--batch-id", batch.batch_id,
            "--operator", "bob", "--decision", "REJECTED",
            "--reason", "failed review",
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["decision"] == "REJECTED"


@pytest.mark.asyncio
async def test_cli_invalid_input_exit_three(cli_database, capsys):
    assert await cli.run_cli(_args("--record-batch")) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
