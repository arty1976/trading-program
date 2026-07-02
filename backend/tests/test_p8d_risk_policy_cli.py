from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_risk_policy_review as cli
from backend.tests.p8d_fixtures import ready_policy_evidence


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p8d_database):
    @asynccontextmanager
    async def _session():
        async with p8d_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8d_database


def _write_evidence(tmp_path, evidence, name="policy.json"):
    source = tmp_path / name
    source.write_text(
        json.dumps({"kis_virtual_risk_policy": evidence.model_dump(mode="json")}),
        encoding="utf-8",
    )
    return source


@pytest.mark.asyncio
async def test_cli_record_review_status_export_and_active(
    cli_database, tmp_path, capsys
):
    evidence = ready_policy_evidence()
    source = _write_evidence(tmp_path, evidence)
    assert (
        await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 2
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--review",
                "--policy-id",
                evidence.risk_policy_id,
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
        await cli.run_cli(_args("--status", "--policy-id", evidence.risk_policy_id))
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["policy_status"]
        == "ACTIVE_READY_CANDIDATE"
    )
    assert await cli.run_cli(_args("--active")) == 0
    active = json.loads(capsys.readouterr().out)
    assert active["resolved"] is True
    assert active["policy_id"] == evidence.risk_policy_id

    output = tmp_path / "policy.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                "--policy-id",
                evidence.risk_policy_id,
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
async def test_cli_missing_policy_is_invalid(cli_database, capsys):
    assert (
        await cli.run_cli(_args("--status", "--policy-id", "VRP-" + "f" * 24)) == 3
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_unsafe_payload_exit_four(cli_database, tmp_path, capsys):
    evidence = ready_policy_evidence()
    payload = {"kis_virtual_risk_policy": evidence.model_dump(mode="json")}
    payload["kis_virtual_risk_policy"]["raw_payload"] = {"token": "unsafe"}
    source = tmp_path / "unsafe.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert (
        await cli.run_cli(_args("--record", "--evidence-json", str(source))) == 4
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
