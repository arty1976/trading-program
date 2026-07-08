from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest

from backend.portfolio.run_factor_candidate_daily_monitoring_review import run_cli
from backend.tests.p8y_fixtures import breach_summary, clear_summary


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
def p8y_cli_database(monkeypatch, p8y_database):
    @asynccontextmanager
    async def _session():
        async with p8y_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_daily_monitoring_review.get_db_session",
        _session,
    )
    return p8y_database


def _write_summary(tmp_path, summary):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(summary.model_dump(mode="json")), encoding="utf-8")
    return path


@pytest.mark.asyncio
async def test_cli_record(p8y_cli_database, tmp_path, capsys):
    summary = breach_summary()
    code = await run_cli(_args(record=str(_write_summary(tmp_path, summary))))
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True
    assert output["monitoring_status"] == "MONITORING_BREACH_FLAGGED"


@pytest.mark.asyncio
async def test_cli_status_clear(p8y_cli_database, tmp_path, capsys):
    summary = clear_summary()
    await run_cli(_args(record=str(_write_summary(tmp_path, summary))))
    capsys.readouterr()
    code = await run_cli(_args(status=summary.summary_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "MONITORING_CLEAR"
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_escalate_produces_candidate(p8y_cli_database, tmp_path, capsys):
    summary = breach_summary()
    await run_cli(_args(record=str(_write_summary(tmp_path, summary))))
    capsys.readouterr()
    review_payload = {
        "summary_id": summary.summary_id,
        "operator_name": "alice",
        "decision": "ESCALATE",
        "reason": "breach needs rollback review",
    }
    review_path = tmp_path / "review.json"
    review_path.write_text(json.dumps(review_payload), encoding="utf-8")
    code = await run_cli(_args(review_json=str(review_path)))
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["decision"] == "ESCALATE"

    code = await run_cli(_args(status=summary.summary_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "ROLLBACK_REVIEW_CANDIDATE"
    assert output["rollback_candidate_count"] == 1


@pytest.mark.asyncio
async def test_cli_export_writes_files(p8y_cli_database, tmp_path, capsys):
    summary = breach_summary()
    await run_cli(_args(record=str(_write_summary(tmp_path, summary))))
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=summary.summary_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code in (0, 1)
    assert out_json.exists() and out_md.exists()
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert (
        exported["candidate_daily_monitoring_persistence"]["rollback_execution_blocked"]
        is True
    )


@pytest.mark.asyncio
async def test_cli_status_not_found(p8y_cli_database, capsys):
    code = await run_cli(_args(status="CDMS-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
