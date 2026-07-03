from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.db as backend_db
import backend.run_factor_candidate_shadow_validation as cli
from backend.tests.p8n_fixtures import (
    candidate_document,
    hook_config,
    make_active_adoption,
)


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def p8n_cli_database(monkeypatch, p8m_database):
    @asynccontextmanager
    async def _session():
        async with p8m_database["factory"]() as session:
            yield session

    monkeypatch.setattr(backend_db, "get_db_session", _session)
    return p8m_database


def _write_inputs(tmp_path, config, candidates=None):
    config_path = tmp_path / "config.json"
    candidate_path = tmp_path / "candidates.json"
    config_path.write_text(
        json.dumps({"factor_hook_config": config.model_dump(mode="json")}),
        encoding="utf-8",
    )
    candidate_path.write_text(
        json.dumps(candidates or candidate_document()), encoding="utf-8"
    )
    return config_path, candidate_path


@pytest.mark.asyncio
async def test_cli_legacy_and_not_ready_exit_codes(
    p8n_cli_database, tmp_path, capsys
):
    config_path, candidate_path = _write_inputs(tmp_path, hook_config())
    assert (
        await cli.run_cli(
            _args(
                "--config-json",
                str(config_path),
                "--candidate-json",
                str(candidate_path),
                "--manifest-path",
                str(tmp_path / "legacy.jsonl"),
            )
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "LEGACY_USED"

    config_path, candidate_path = _write_inputs(
        tmp_path, hook_config(apply_active_adoption=True)
    )
    assert (
        await cli.run_cli(
            _args(
                "--config-json",
                str(config_path),
                "--candidate-json",
                str(candidate_path),
                "--manifest-path",
                str(tmp_path / "not-ready.jsonl"),
            )
        )
        == 2
    )


@pytest.mark.asyncio
async def test_cli_shadow_validated_exit_zero(p8n_cli_database, tmp_path, capsys):
    async with p8n_cli_database["factory"]() as session:
        adoption = await make_active_adoption(session)
        await session.commit()
    config_path, candidate_path = _write_inputs(
        tmp_path,
        hook_config(
            apply_active_adoption=True,
            expected_policy_fingerprint=adoption.policy_fingerprint,
        ),
    )
    assert (
        await cli.run_cli(
            _args(
                "--config-json",
                str(config_path),
                "--candidate-json",
                str(candidate_path),
                "--manifest-path",
                str(tmp_path / "shadow.jsonl"),
            )
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "SHADOW_VALIDATED"


@pytest.mark.asyncio
async def test_cli_fail_and_unsafe_exit_codes(p8n_cli_database, tmp_path, capsys):
    config_path, candidate_path = _write_inputs(
        tmp_path, hook_config(min_cross_section=20)
    )
    assert (
        await cli.run_cli(
            _args(
                "--config-json",
                str(config_path),
                "--candidate-json",
                str(candidate_path),
                "--manifest-path",
                str(tmp_path / "fail.jsonl"),
            )
        )
        == 3
    )
    capsys.readouterr()

    unsafe = candidate_document()
    unsafe["raw_payload"] = {"token": "never-store"}
    config_path, candidate_path = _write_inputs(tmp_path, hook_config(), unsafe)
    assert (
        await cli.run_cli(
            _args(
                "--config-json",
                str(config_path),
                "--candidate-json",
                str(candidate_path),
                "--manifest-path",
                str(tmp_path / "unsafe.jsonl"),
            )
        )
        == 4
    )
