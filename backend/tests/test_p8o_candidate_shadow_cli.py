from __future__ import annotations

import json
from argparse import Namespace

import pytest

from backend.portfolio.factor_candidate_shadow_contracts import (
    export_candidate_shadow_json,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
)
from backend.run_factor_candidate_shadow_review import build_parser, run_cli
from backend.tests.p8o_fixtures import (
    P8O_NOW,
    legacy_used_evidence,
    shadow_validated_evidence,
)


@pytest.fixture
def p8o_cli_database(monkeypatch, p8o_database):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        async with p8o_database["factory"]() as session:
            yield session

    monkeypatch.setattr("backend.run_factor_candidate_shadow_review.get_db_session", _session)
    return p8o_database


@pytest.mark.asyncio
async def test_cli_record(p8o_cli_database, tmp_path, capsys):
    async with p8o_cli_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    payload = export_candidate_shadow_json(evidence)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")
    args = Namespace(
        record=str(evidence_path),
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    code = await run_cli(args)
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True


@pytest.mark.asyncio
async def test_cli_status(p8o_cli_database, tmp_path, capsys):
    async with p8o_cli_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    payload = export_candidate_shadow_json(evidence)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")
    args = Namespace(
        record=str(evidence_path),
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    await run_cli(args)
    capsys.readouterr()

    args2 = Namespace(
        record=None,
        review_json=None,
        rollout_policy_json=None,
        status=evidence.validation_id,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    code = await run_cli(args2)
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (0, 1, 2)
    assert "evidence_status" in output


@pytest.mark.asyncio
async def test_cli_review(p8o_cli_database, tmp_path, capsys):
    async with p8o_cli_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    payload = export_candidate_shadow_json(evidence)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")
    args = Namespace(
        record=str(evidence_path),
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    await run_cli(args)
    capsys.readouterr()

    review_payload = {
        "shadow_validation_id": evidence.validation_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "ok",
    }
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review_payload), encoding="utf-8")
    args2 = Namespace(
        record=None,
        review_json=str(review_path),
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    code = await run_cli(args2)
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["decision"] == "APPROVED"


@pytest.mark.asyncio
async def test_cli_export_json_md(p8o_cli_database, tmp_path, capsys):
    async with p8o_cli_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    payload = export_candidate_shadow_json(evidence)
    evidence_path = tmp_path / "evidence.json"
    evidence_path.write_text(json.dumps(payload), encoding="utf-8")
    args = Namespace(
        record=str(evidence_path),
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    await run_cli(args)
    capsys.readouterr()

    output_json = tmp_path / "output.json"
    output_md = tmp_path / "output.md"
    args2 = Namespace(
        record=None,
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=evidence.validation_id,
        output_json=str(output_json),
        output_md=str(output_md),
        json=True,
    )
    code = await run_cli(args2)
    assert code in (0, 1, 2)
    assert output_json.exists()
    assert output_md.exists()
    md_content = output_md.read_text(encoding="utf-8")
    assert "P8O" in md_content


@pytest.mark.asyncio
async def test_cli_status_not_found(p8o_cli_database, capsys):
    args = Namespace(
        record=None,
        review_json=None,
        rollout_policy_json=None,
        status="nonexistent",
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    code = await run_cli(args)
    assert code == 2
    output = json.loads(capsys.readouterr().out.strip())
    assert output["status"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_cli_no_action(p8o_cli_database, capsys):
    args = Namespace(
        record=None,
        review_json=None,
        rollout_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    code = await run_cli(args)
    assert code == 3


@pytest.mark.asyncio
async def test_cli_exit_code_map():
    from backend.run_factor_candidate_shadow_review import _EXIT
    assert _EXIT[CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE] == 0
    assert _EXIT[CandidateShadowPersistenceStatus.REVIEW_ONLY] == 0
    assert _EXIT[CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED] == 1
    assert _EXIT[CandidateShadowPersistenceStatus.FAIL] == 1
    assert _EXIT[CandidateShadowPersistenceStatus.NOT_READY] == 2
