from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest

import backend.run_factor_candidate_shadow_review as cli
from backend.portfolio.factor_candidate_shadow_contracts import (
    export_candidate_shadow_json,
)
from backend.tests.p8o_fixtures import (
    fail_evidence,
    legacy_evidence,
    permissive_policy,
    shadow_evidence,
)


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


@pytest.fixture
def p8o_cli_database(monkeypatch, p8o_database):
    @asynccontextmanager
    async def _session():
        async with p8o_database["factory"]() as session:
            yield session

    monkeypatch.setattr(cli, "get_db_session", _session)
    return p8o_database


def _write_evidence(tmp_path, evidence, name="evidence.json"):
    path = tmp_path / name
    path.write_text(
        json.dumps(export_candidate_shadow_json(evidence)), encoding="utf-8"
    )
    return path


def _write_policy(tmp_path, policy=None):
    path = tmp_path / "policy.json"
    policy = policy or permissive_policy()
    path.write_text(
        json.dumps({"rollout_policy": policy.model_dump(mode="json")}),
        encoding="utf-8",
    )
    return path


@pytest.mark.asyncio
async def test_cli_record_review_status_and_export(
    p8o_cli_database, tmp_path, capsys
):
    async with p8o_cli_database["factory"]() as session:
        evidence = await shadow_evidence(session)
        await session.commit()
    source = _write_evidence(tmp_path, evidence)
    policy = _write_policy(tmp_path)
    assert (
        await cli.run_cli(
            _args(
                "--record", str(source), "--rollout-policy-json", str(policy)
            )
        )
        == 2
    )
    capsys.readouterr()

    review = tmp_path / "review.json"
    review.write_text(
        json.dumps(
            {
                "shadow_validation_id": evidence.validation_id,
                "operator_name": "alice",
                "decision": "APPROVED",
                "reason": "reviewed shadow drift",
            }
        ),
        encoding="utf-8",
    )
    assert (
        await cli.run_cli(
            _args(
                "--review-json", str(review), "--rollout-policy-json", str(policy)
            )
        )
        == 0
    )
    capsys.readouterr()
    assert (
        await cli.run_cli(
            _args(
                "--status",
                evidence.validation_id,
                "--rollout-policy-json",
                str(policy),
            )
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["rollout_status"] == (
        "ROLLOUT_REVIEW_CANDIDATE"
    )

    output_json = tmp_path / "export.json"
    output_md = tmp_path / "export.md"
    assert (
        await cli.run_cli(
            _args(
                "--export",
                evidence.validation_id,
                "--rollout-policy-json",
                str(policy),
                "--output-json",
                str(output_json),
                "--output-md",
                str(output_md),
            )
        )
        == 0
    )
    assert output_json.exists() and output_md.exists()


@pytest.mark.asyncio
async def test_cli_exit_codes_review_only_blocked_fail_invalid_and_unsafe(
    p8o_cli_database, tmp_path, capsys
):
    legacy = await legacy_evidence()
    assert await cli.run_cli(_args("--record", str(_write_evidence(tmp_path, legacy, "legacy.json")))) == 0
    capsys.readouterr()

    async with p8o_cli_database["factory"]() as session:
        shadow = await shadow_evidence(session)
        await session.commit()
    assert await cli.run_cli(_args("--record", str(_write_evidence(tmp_path, shadow, "shadow.json")))) == 1
    capsys.readouterr()

    failed = await fail_evidence()
    assert await cli.run_cli(_args("--record", str(_write_evidence(tmp_path, failed, "fail.json")))) == 1
    capsys.readouterr()

    assert await cli.run_cli(_args("--status", "missing-validation")) == 3
    capsys.readouterr()

    unsafe = export_candidate_shadow_json(legacy)
    unsafe["raw_payload"] = {"token": "do-not-store"}
    unsafe_path = tmp_path / "unsafe.json"
    unsafe_path.write_text(json.dumps(unsafe), encoding="utf-8")
    assert await cli.run_cli(_args("--record", str(unsafe_path))) == 4
