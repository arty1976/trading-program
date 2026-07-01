from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_batch_paper_runner as cli
from backend.tests.p7g_fixtures import execution_plan


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p7g_database):
    @asynccontextmanager
    async def _session():
        async with p7g_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p7g_database


def _write_plan(tmp_path):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(execution_plan().model_dump(mode="json")), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_cli_full_run_records_and_exports(cli_database, tmp_path, capsys):
    source = _write_plan(tmp_path)
    output_json = tmp_path / "run.json"
    output_md = tmp_path / "run.md"
    code = await cli.run_cli(
        _args(
            "--plan-json", str(source),
            "--fill-mode", "full",
            "--record-to-db",
            "--output-json", str(output_json),
            "--output-md", str(output_md),
            "--json",
        )
    )
    summary = json.loads(capsys.readouterr().out)
    assert code == 0
    assert summary["status"] == "COMPLETED"
    assert summary["submitted"] is False
    assert summary["oms_submit_attempted"] is False
    assert output_json.exists() and output_md.exists()


@pytest.mark.asyncio
async def test_cli_failure_evidence_exits_one(cli_database, tmp_path, capsys):
    source = _write_plan(tmp_path)
    code = await cli.run_cli(
        _args(
            "--plan-json", str(source),
            "--fill-mode", "fail",
            "--failure-index", "1",
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["status"] == "ROLLED_BACK"


@pytest.mark.asyncio
async def test_cli_invalid_input_exits_three(cli_database, tmp_path, capsys):
    path = tmp_path / "invalid.json"
    path.write_text("{}", encoding="utf-8")
    assert await cli.run_cli(_args("--plan-json", str(path))) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_unsafe_input_exits_four(cli_database, tmp_path, capsys):
    path = tmp_path / "unsafe.json"
    path.write_text(json.dumps({"token": "do-not-store"}), encoding="utf-8")
    assert await cli.run_cli(_args("--plan-json", str(path))) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
