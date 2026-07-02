from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_multirun_readiness_review as cli
from backend.tests.p7j_fixtures import readiness_bundle


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p7j_database):
    @asynccontextmanager
    async def _session():
        async with p7j_database["factory"]() as session:
            yield session
    monkeypatch.setattr(cli, "get_db_session", _session)
    return p7j_database


@pytest.mark.asyncio
async def test_cli_record_review_status_and_export(cli_database, tmp_path, capsys):
    evidence, companions = readiness_bundle()
    source = tmp_path / "evidence.json"
    source.write_text(json.dumps({"readiness_evidence": evidence.model_dump(mode="json"), "run_companions": [item.model_dump(mode="json") for item in companions]}), encoding="utf-8")
    assert await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 2
    capsys.readouterr()
    assert await cli.run_cli(_args("--review", "--readiness-id", evidence.readiness_id, "--operator", "alice", "--decision", "APPROVED", "--reason", "reviewed")) == 0
    capsys.readouterr()
    assert await cli.run_cli(_args("--status", "--readiness-id", evidence.readiness_id)) == 0
    assert json.loads(capsys.readouterr().out)["readiness_status"] == "READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW"
    output = tmp_path / "readiness.md"
    assert await cli.run_cli(_args("--export", "--readiness-id", evidence.readiness_id, "--format", "md", "--output", str(output))) == 0
    assert "Order submission allowed: false" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_missing_readiness_is_invalid(cli_database, capsys):
    assert await cli.run_cli(_args("--status", "--readiness-id", "MVR-" + "f" * 24)) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
