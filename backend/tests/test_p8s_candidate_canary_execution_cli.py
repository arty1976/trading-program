from __future__ import annotations

import json
from argparse import Namespace

import pytest

from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as Status,
)
from backend.portfolio.run_factor_candidate_canary_execution_review import (
    build_parser,
    run_cli,
)
from backend.tests.p8s_execution_fixtures import observed_evidence


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        review_json=None,
        review_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest.fixture
def p8s_cli_database(monkeypatch, p8s_database):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _session():
        async with p8s_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_canary_execution_review."
        "get_db_session",
        _session,
    )
    return p8s_database


def _write_evidence(tmp_path):
    evidence = observed_evidence()
    payload = export_candidate_canary_execution_json(evidence)
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return evidence, path


@pytest.mark.asyncio
async def test_cli_record(p8s_cli_database, tmp_path, capsys):
    _, path = _write_evidence(tmp_path)
    code = await run_cli(_args(record=str(path)))
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True


@pytest.mark.asyncio
async def test_cli_status(p8s_cli_database, tmp_path, capsys):
    evidence, path = _write_evidence(tmp_path)
    await run_cli(_args(record=str(path)))
    capsys.readouterr()
    code = await run_cli(_args(status=evidence.execution_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (0, 1, 2)
    assert "evidence_status" in output
    assert output["ranking_application_blocked"] is True


@pytest.mark.asyncio
async def test_cli_review(p8s_cli_database, tmp_path, capsys):
    evidence, path = _write_evidence(tmp_path)
    await run_cli(_args(record=str(path)))
    capsys.readouterr()
    review_payload = {
        "execution_id": evidence.execution_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "ok",
    }
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review_payload), encoding="utf-8")
    code = await run_cli(_args(review_json=str(review_path)))
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["decision"] == "APPROVED"


@pytest.mark.asyncio
async def test_cli_status_review_candidate_after_approval(
    p8s_cli_database, tmp_path, capsys
):
    evidence, path = _write_evidence(tmp_path)
    await run_cli(_args(record=str(path)))
    review_payload = {
        "execution_id": evidence.execution_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "ok",
    }
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review_payload), encoding="utf-8")
    await run_cli(_args(review_json=str(review_path)))
    capsys.readouterr()
    code = await run_cli(_args(status=evidence.execution_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == Status.CANARY_REVIEW_CANDIDATE.value


@pytest.mark.asyncio
async def test_cli_export_json_md(p8s_cli_database, tmp_path, capsys):
    evidence, path = _write_evidence(tmp_path)
    await run_cli(_args(record=str(path)))
    capsys.readouterr()
    output_json = tmp_path / "output.json"
    output_md = tmp_path / "output.md"
    code = await run_cli(
        _args(
            export=evidence.execution_id,
            output_json=str(output_json),
            output_md=str(output_md),
        )
    )
    assert code in (0, 1, 2)
    assert output_json.exists()
    assert output_md.exists()
    assert "P8S" in output_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_not_found(p8s_cli_database, capsys):
    code = await run_cli(_args(status="CSCE-" + "0" * 24))
    assert code == 2
    output = json.loads(capsys.readouterr().out.strip())
    assert output["status"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_cli_no_action(p8s_cli_database, capsys):
    code = await run_cli(_args())
    assert code == 3


def test_cli_exit_code_map():
    from backend.portfolio.run_factor_candidate_canary_execution_review import _EXIT

    assert _EXIT[Status.CANARY_REVIEW_CANDIDATE] == 0
    assert _EXIT[Status.REVIEW_ONLY] == 0
    assert _EXIT[Status.CANARY_BLOCKED] == 1
    assert _EXIT[Status.FAIL] == 1
    assert _EXIT[Status.NOT_READY] == 2


def test_parser_builds():
    assert build_parser() is not None
