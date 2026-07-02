from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_pretrade_risk_review as cli
from backend.tests.p8f_fixtures import pass_evaluation


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p8f_database):
    @asynccontextmanager
    async def _session():
        async with p8f_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8f_database


def _write_evidence(tmp_path, evidence, name="evaluation.json"):
    source = tmp_path / name
    source.write_text(
        json.dumps({"kis_virtual_pretrade_risk": evidence.model_dump(mode="json")}),
        encoding="utf-8",
    )
    return source


@pytest.mark.asyncio
async def test_cli_record_review_status_and_export(cli_database, tmp_path, capsys):
    evidence = pass_evaluation()
    source = _write_evidence(tmp_path, evidence)
    assert (
        await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 2
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--review",
                "--evaluation-id",
                evidence.pretrade_risk_id,
                "--operator",
                "alice",
                "--decision",
                "APPROVED",
                "--reason",
                "reviewed",
            )
        )
        == 0
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args("--status", "--evaluation-id", evidence.pretrade_risk_id)
        )
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["evaluation_status"]
        == "EXECUTION_REVIEW_CANDIDATE"
    )
    output = tmp_path / "evaluation.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                "--evaluation-id",
                evidence.pretrade_risk_id,
                "--format",
                "md",
                "--output",
                str(output),
            )
        )
        == 0
    )
    assert "Order submission allowed: false" in output.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_missing_evaluation_is_invalid(cli_database, capsys):
    assert (
        await cli.run_cli(
            _args("--status", "--evaluation-id", "PRE-" + "f" * 24)
        )
        == 3
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_unsafe_payload_exit_four(cli_database, tmp_path, capsys):
    evidence = pass_evaluation()
    payload = {"kis_virtual_pretrade_risk": evidence.model_dump(mode="json")}
    payload["kis_virtual_pretrade_risk"]["raw_payload"] = {"token": "unsafe"}
    source = tmp_path / "unsafe.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert (
        await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 4
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
