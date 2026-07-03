from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_factor_engine_validation as cli
from backend.tests.p8m_fixtures import factor_rows, hook_config, make_active_adoption


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _args(tmp_path, config, rows, **extra):
    items = [
        "--config-json",
        str(_write(tmp_path / "config.json", config.model_dump(mode="json"))),
        "--input-json",
        str(_write(tmp_path / "input.json", {"rows": [row.model_dump(mode="json") for row in rows]})),
        "--manifest-path",
        str(tmp_path / "manifest.jsonl"),
    ]
    for key, value in extra.items():
        items.extend([f"--{key}", str(value)])
    return cli.build_parser().parse_args(items)


@pytest.fixture
def cli_database(monkeypatch, p8m_database):
    @asynccontextmanager
    async def _session():
        async with p8m_database["factory"]() as session:
            yield session

    monkeypatch.setattr("backend.db.get_db_session", _session)
    return p8m_database


@pytest.mark.asyncio
async def test_cli_legacy_exit_zero(tmp_path, capsys):
    output = tmp_path / "report.md"
    args = _args(tmp_path, hook_config(), factor_rows(8), **{"output-md": output})
    assert await cli.run_cli(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "LEGACY_USED"
    assert payload["submitted"] is False
    assert "grants no order permission" in output.read_text(encoding="utf-8").lower()


@pytest.mark.asyncio
async def test_cli_adoption_validated_exit_zero(cli_database, tmp_path, capsys):
    async with cli_database["factory"]() as session:
        await make_active_adoption(session)
        await session.commit()
    config = hook_config(apply_active_adoption=True)
    assert await cli.run_cli(_args(tmp_path, config, factor_rows(8))) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "ADOPTION_VALIDATED"


@pytest.mark.asyncio
async def test_cli_not_ready_exit_two(cli_database, tmp_path, capsys):
    config = hook_config(apply_active_adoption=True)
    assert await cli.run_cli(_args(tmp_path, config, factor_rows(8))) == 2
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


@pytest.mark.asyncio
async def test_cli_fail_exit_three(tmp_path, capsys):
    assert await cli.run_cli(_args(tmp_path, hook_config(), factor_rows(3))) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


@pytest.mark.asyncio
async def test_cli_unsafe_input_exit_four(tmp_path, capsys):
    rows = [row.model_dump(mode="json") for row in factor_rows(8)]
    document = {"rows": rows, "raw_payload": {"token": "leak"}}
    args = cli.build_parser().parse_args(
        [
            "--config-json",
            str(_write(tmp_path / "config.json", hook_config().model_dump(mode="json"))),
            "--input-json",
            str(_write(tmp_path / "input.json", document)),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        ]
    )
    assert await cli.run_cli(args) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
