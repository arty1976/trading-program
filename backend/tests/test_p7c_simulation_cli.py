from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_order_simulation_review as cli
from backend.tests.p7c_fixtures import simulation_result


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p7c_database):
    @asynccontextmanager
    async def _session():
        async with p7c_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p7c_database


@pytest.mark.asyncio
async def test_cli_record_status_review_and_export(cli_database, tmp_path, capsys):
    result = simulation_result()
    source = tmp_path / "simulation.json"
    source.write_text(json.dumps(result.model_dump(mode="json")), encoding="utf-8")

    code = await cli.run_cli(
        _args("--record-simulation", "--simulation-result-json", str(source), "--json")
    )
    assert code == 0
    recorded = json.loads(capsys.readouterr().out)
    assert recorded["submitted"] is False
    assert recorded["oms_submit_attempted"] is False

    code = await cli.run_cli(
        _args("--status", "--simulation-result-id", result.simulation_id, "--json")
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out)["readiness_outcome"] == "MISSING_REVIEW"

    code = await cli.run_cli(
        _args(
            "--review",
            "--simulation-result-id",
            result.simulation_id,
            "--operator",
            "alice",
            "--decision",
            "APPROVED",
            "--reason",
            "verified",
            "--json",
        )
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "APPROVED"

    output = tmp_path / "audit.md"
    code = await cli.run_cli(
        _args(
            "--export",
            "--simulation-result-id",
            result.simulation_id,
            "--format",
            "md",
            "--output",
            str(output),
        )
    )
    assert code == 0
    assert "Readiness: **READY**" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_rejected_review_exits_one(cli_database, tmp_path, capsys):
    result = simulation_result()
    source = tmp_path / "simulation.json"
    source.write_text(json.dumps(result.model_dump(mode="json")), encoding="utf-8")
    assert await cli.run_cli(
        _args("--record", "--simulation-result-json", str(source))
    ) == 0
    capsys.readouterr()
    code = await cli.run_cli(
        _args(
            "--review",
            "--simulation-result-id",
            result.simulation_id,
            "--operator",
            "bob",
            "--decision",
            "REJECTED",
            "--reason",
            "mismatch suspected",
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out)["decision"] == "REJECTED"


@pytest.mark.asyncio
async def test_cli_missing_input_exits_three(cli_database, capsys):
    code = await cli.run_cli(_args("--record-simulation"))
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
