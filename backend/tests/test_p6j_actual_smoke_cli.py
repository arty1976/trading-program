from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_kis_virtual_actual_readonly_smoke as cli
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_operator_review import submit_operator_review
from backend.tests.p6i_fixtures import (
    NOW as P6I_NOW,
    build_snapshot,
    fixture_smoke_result,
)
from backend.tests.p6j_fixtures import FakeReadOnlySource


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
def patched_db(p6i_database, monkeypatch):
    factory = p6i_database["factory"]

    def _factory():
        @asynccontextmanager
        async def _cm():
            async with factory() as session:
                yield session

        return _cm()

    monkeypatch.setattr(cli, "get_db_session", _factory)
    return p6i_database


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
async def test_cli_confirmed_and_approved_contacts_once(patched_db, tmp_path, capsys, monkeypatch):
    smoke = await _seed(patched_db["factory"], approve=True)
    fake = FakeReadOnlySource()
    monkeypatch.setattr(cli, "_build_real_source", lambda: fake)

    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
            confirm_kis_virtual_readonly_smoke=True,
            record_to_db=True,
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "PASS"
    assert payload["contacted_kis"] is True
    assert payload["network_calls"] == 2
    assert payload["recorded_smoke_result_id"] is not None
    assert payload["order_endpoint_called"] is False
    assert payload["signing_endpoint_called"] is False
    assert payload["cash_order_endpoint_called"] is False
    assert fake.reads == 2
    assert (tmp_path / "out" / "kis_virtual_actual_smoke_manifest.jsonl").exists()


@pytest.mark.asyncio
async def test_cli_not_confirmed_makes_no_contact(patched_db, tmp_path, capsys, monkeypatch):
    smoke = await _seed(patched_db["factory"], approve=True)
    fake = FakeReadOnlySource()
    builder_calls = {"n": 0}

    def _builder():
        builder_calls["n"] += 1
        return fake

    monkeypatch.setattr(cli, "_build_real_source", _builder)
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
        )
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["failure_reason"] == "NOT_CONFIRMED"
    assert payload["contacted_kis"] is False
    assert builder_calls["n"] == 0
    assert fake.reads == 0


@pytest.mark.asyncio
async def test_cli_not_approved_makes_no_contact(patched_db, tmp_path, capsys, monkeypatch):
    smoke = await _seed(patched_db["factory"], approve=False)
    fake = FakeReadOnlySource()
    builder_calls = {"n": 0}

    def _builder():
        builder_calls["n"] += 1
        return fake

    monkeypatch.setattr(cli, "_build_real_source", _builder)
    code = await cli.run_cli(
        _args(
            smoke_result_id=smoke.result_id,
            operator="alice",
            manifest_dir=str(tmp_path / "out"),
            confirm_kis_virtual_readonly_smoke=True,
        )
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["failure_reason"] == "APPROVAL_NOT_GRANTED"
    assert payload["contacted_kis"] is False
    assert builder_calls["n"] == 0
    assert fake.reads == 0


@pytest.mark.asyncio
async def test_cli_unknown_smoke_id_exit_three(patched_db, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_build_real_source", lambda: FakeReadOnlySource())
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
