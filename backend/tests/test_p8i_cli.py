from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_backtest_review as cli
from backend.backtest.report import export_backtest_json
from backend.tests.p8i_fixtures import backtest_result, robust_evidence


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p8i_database):
    @asynccontextmanager
    async def _session():
        async with p8i_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8i_database


@pytest.mark.asyncio
async def test_cli_record_result(cli_database, tmp_path, capsys):
    source = tmp_path / "result.json"
    source.write_text(json.dumps(export_backtest_json(backtest_result())), encoding="utf-8")
    assert await cli.run_cli(_args("--record-result", "--result-json", str(source))) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["stored"] is True
    assert payload["order_submission_allowed"] is False


@pytest.mark.asyncio
async def test_cli_record_review_status_and_export(cli_database, tmp_path, capsys):
    evidence = robust_evidence()
    source = tmp_path / "evidence.json"
    source.write_text(
        json.dumps({"walkforward_evidence": evidence.model_dump(mode="json")}),
        encoding="utf-8",
    )
    assert (
        await cli.run_cli(_args("--record-walkforward", "--evidence-json", str(source)))
        == 2
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--review",
                "--walkforward-id",
                evidence.walkforward_id,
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
        await cli.run_cli(_args("--status", "--walkforward-id", evidence.walkforward_id))
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["evidence_status"] == "PROMOTION_CANDIDATE"
    )
    output = tmp_path / "evidence.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                "--walkforward-id",
                evidence.walkforward_id,
                "--format",
                "md",
                "--output",
                str(output),
            )
        )
        == 0
    )
    assert "grants no order permission" in output.read_text(encoding="utf-8").lower()


@pytest.mark.asyncio
async def test_cli_missing_evidence_is_invalid(cli_database, capsys):
    assert (
        await cli.run_cli(_args("--status", "--walkforward-id", "WFR-" + "f" * 24)) == 3
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_unsafe_payload_exit_four(cli_database, tmp_path, capsys):
    document = {"walkforward_evidence": robust_evidence().model_dump(mode="json")}
    document["raw_payload"] = {"token": "leak"}
    source = tmp_path / "unsafe.json"
    source.write_text(json.dumps(document), encoding="utf-8")
    assert (
        await cli.run_cli(_args("--record-walkforward", "--evidence-json", str(source)))
        == 4
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
