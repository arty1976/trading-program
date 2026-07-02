from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_live_gate_design_review as cli
from backend.tests.p8b_fixtures import ready_design


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def cli_database(monkeypatch, p8b_database):
    @asynccontextmanager
    async def _session():
        async with p8b_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8b_database


@pytest.mark.asyncio
async def test_cli_record_review_status_and_export(
    cli_database, tmp_path, capsys
):
    evidence = ready_design()
    source = tmp_path / "design.json"
    source.write_text(
        json.dumps(
            {"kis_virtual_live_gate_design": evidence.model_dump(mode="json")}
        ),
        encoding="utf-8",
    )
    assert (
        await cli.run_cli(
            _args("--record", "--evidence-json", str(source))
        )
        == 2
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--review",
                "--design-id",
                evidence.design_id,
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
            _args("--status", "--design-id", evidence.design_id)
        )
        == 0
    )
    assert (
        json.loads(capsys.readouterr().out)["design_status"]
        == "READY_FOR_IMPLEMENTATION"
    )
    output = tmp_path / "design.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                "--design-id",
                evidence.design_id,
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
async def test_cli_missing_design_is_invalid(cli_database, capsys):
    assert (
        await cli.run_cli(
            _args("--status", "--design-id", "VGD-" + "f" * 24)
        )
        == 3
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


@pytest.mark.asyncio
async def test_cli_unsafe_payload_exit_four(cli_database, tmp_path, capsys):
    source = tmp_path / "unsafe.json"
    source.write_text(
        json.dumps(
            {
                "kis_virtual_live_gate_design": ready_design().model_dump(
                    mode="json"
                ),
                "raw_payload": {"token": "unsafe"},
            }
        ),
        encoding="utf-8",
    )
    # The CLI only accepts the typed evidence node, so put the unsafe field there.
    payload = json.loads(source.read_text(encoding="utf-8"))
    payload["kis_virtual_live_gate_design"]["raw_payload"] = payload.pop(
        "raw_payload"
    )
    source.write_text(json.dumps(payload), encoding="utf-8")
    assert (
        await cli.run_cli(
            _args("--record", "--evidence-json", str(source))
        )
        == 4
    )
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
