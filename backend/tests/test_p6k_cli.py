from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_readonly_once as cli
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_operator_review import submit_operator_review
from backend.tests.p6i_fixtures import (
    NOW as P6I_NOW,
    build_snapshot,
    fixture_smoke_result,
)
from backend.tests.p6k_fixtures import FakeReadOnlySource, valid_settings


def _args(**kwargs):
    argv = []
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not None:
            argv.extend([flag, str(value)])
    return cli.build_parser().parse_args(argv)


@pytest.fixture
def wired(p6i_database, monkeypatch):
    factory = p6i_database["factory"]

    def _factory():
        @asynccontextmanager
        async def _cm():
            async with factory() as session:
                yield session

        return _cm()

    monkeypatch.setattr(cli, "get_db_session", _factory)
    monkeypatch.setattr(cli, "get_settings", lambda: valid_settings())

    builder = {"calls": 0, "sources": []}

    def _build():
        builder["calls"] += 1
        source = FakeReadOnlySource()
        builder["sources"].append(source)
        return source

    monkeypatch.setattr(cli, "_build_real_source", _build)
    return {"factory": factory, "builder": builder}


async def _seed(factory, *, approve: bool):
    smoke = fixture_smoke_result()
    async with factory() as session:
        repo = KisVirtualEvidenceRepository(session)
        await repo.record_smoke_run(smoke, portfolio_snapshot=build_snapshot(), now=P6I_NOW)
        if approve:
            await submit_operator_review(
                repo,
                smoke_result_id=smoke.result_id,
                operator_name="alice",
                decision="APPROVED",
                reason="verified",
                now=P6I_NOW,
            )
        await session.commit()
    return smoke


@pytest.mark.asyncio
async def test_cli_pass_then_duplicate_then_repeat(wired, tmp_path, capsys):
    smoke = await _seed(wired["factory"], approve=True)
    out = str(tmp_path / "out")

    # 1) first confirmed+approved run -> PASS exit 0, contacts once, records to P6I
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=out,
            confirm_kis_virtual_readonly_smoke=True,
            record_to_db=True,
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "PASS"
    assert payload["contacted_kis"] is True
    assert payload["p6i_record_id"] is not None
    assert payload["network_calls"] == 2
    assert wired["builder"]["calls"] == 1

    # 2) duplicate without allow-repeat -> blocked exit 2, no new contact
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=out,
            confirm_kis_virtual_readonly_smoke=True,
            record_to_db=True,
        )
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["outcome_reason"] == "DUPLICATE_EXECUTION"
    assert wired["builder"]["calls"] == 1  # builder not invoked again

    # 3) allow-repeat without reason -> exit 3
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=out,
            confirm_kis_virtual_readonly_smoke=True,
            record_to_db=True,
            allow_repeat_readonly_smoke=True,
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["outcome_reason"] == "REPEAT_REASON_REQUIRED"
    assert wired["builder"]["calls"] == 1

    # 4) allow-repeat with reason -> PASS exit 0
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            reason="scheduled ops recheck",
            manifest_dir=out,
            confirm_kis_virtual_readonly_smoke=True,
            record_to_db=True,
            allow_repeat_readonly_smoke=True,
        )
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["status"] == "PASS"
    assert wired["builder"]["calls"] == 2


@pytest.mark.asyncio
async def test_cli_not_confirmed_makes_no_contact(wired, tmp_path, capsys):
    smoke = await _seed(wired["factory"], approve=True)
    code = await cli.run_cli(
        _args(smoke_result_id=smoke.result_id, operator="alice", manifest_dir=str(tmp_path / "out"))
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["outcome_reason"] == "NOT_CONFIRMED"
    assert wired["builder"]["calls"] == 0


@pytest.mark.asyncio
async def test_cli_not_approved_makes_no_contact(wired, tmp_path, capsys):
    smoke = await _seed(wired["factory"], approve=False)
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
            confirm_kis_virtual_readonly_smoke=True,
        )
    )
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["outcome_reason"] == "APPROVAL_NOT_GRANTED"
    assert wired["builder"]["calls"] == 0


@pytest.mark.asyncio
async def test_cli_env_invalid_makes_no_contact(wired, tmp_path, capsys, monkeypatch):
    smoke = await _seed(wired["factory"], approve=True)
    monkeypatch.setattr(cli, "get_settings", lambda: valid_settings(TRADING_MODE="dry_run"))
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
            confirm_kis_virtual_readonly_smoke=True,
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["outcome_reason"] == "ENV_INVALID"
    assert wired["builder"]["calls"] == 0


@pytest.mark.asyncio
async def test_cli_unknown_smoke_id_exit_three(wired, tmp_path, capsys):
    code = await cli.run_cli(
        _args(
            smoke_result_id="KVS-" + "a" * 24,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
            confirm_kis_virtual_readonly_smoke=True,
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"
