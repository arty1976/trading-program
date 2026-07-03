from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_factor_adoption_review as cli
from backend.backtest.factor_comparison_report import export_factor_comparison_json
from backend.tests.p8l_fixtures import improved_evidence


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def p8l_cli_database(monkeypatch, p8l_database):
    @asynccontextmanager
    async def _session():
        async with p8l_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8l_database


@pytest.mark.asyncio
async def test_cli_record_review_adopt_active_export_and_revoke(
    p8l_cli_database, tmp_path, capsys
):
    evidence = improved_evidence()
    source = tmp_path / "p8k-evidence.json"
    source.write_text(
        json.dumps(export_factor_comparison_json(evidence)), encoding="utf-8"
    )
    assert (
        await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 2
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--review",
                "--comparison-id",
                evidence.comparison_id,
                "--operator",
                "alice",
                "--decision",
                "APPROVED",
                "--reason",
                "verified",
            )
        )
        == 0
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--adopt",
                "--comparison-id",
                evidence.comparison_id,
                "--operator",
                "alice",
                "--reason",
                "adopt",
            )
        )
        == 0
    )
    adoption_id = json.loads(capsys.readouterr().out)["adoption_id"]
    assert await cli.run_cli(_args("--active")) == 0
    assert json.loads(capsys.readouterr().out)["resolved"] is True

    output = tmp_path / "adoption.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                "--comparison-id",
                evidence.comparison_id,
                "--format",
                "md",
                "--output",
                str(output),
            )
        )
        == 0
    )
    capsys.readouterr()
    assert "grants no order permission" in output.read_text(encoding="utf-8").lower()
    assert (
        await cli.run_cli(
            _args(
                "--revoke-adoption",
                "--adoption-id",
                adoption_id,
                "--operator",
                "alice",
                "--reason",
                "retire",
            )
        )
        == 0
    )
    capsys.readouterr()
    assert await cli.run_cli(_args("--active")) == 2


@pytest.mark.asyncio
async def test_cli_exit_codes_one_three_and_four(p8l_cli_database, tmp_path, capsys):
    evidence = improved_evidence()
    source = tmp_path / "p8k-evidence.json"
    source.write_text(
        json.dumps(export_factor_comparison_json(evidence)), encoding="utf-8"
    )
    assert await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 2
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--adopt",
                "--comparison-id",
                evidence.comparison_id,
                "--operator",
                "alice",
                "--reason",
                "not approved",
            )
        )
        == 1
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args("--status", "--comparison-id", "FSC-" + "f" * 24)
        )
        == 3
    )
    capsys.readouterr()

    unsafe = export_factor_comparison_json(evidence)
    unsafe["raw_payload"] = {"token": "must-not-persist"}
    unsafe_source = tmp_path / "unsafe.json"
    unsafe_source.write_text(json.dumps(unsafe), encoding="utf-8")
    assert (
        await cli.run_cli(
            _args("--record", "--evidence-json", str(unsafe_source))
        )
        == 4
    )
