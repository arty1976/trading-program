from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest

from backend.portfolio.factor_candidate_rollback_transition_export import (
    export_rollback_transition_apply_json,
)
from backend.portfolio.run_factor_candidate_rollback_transition_review import run_cli
from backend.tests.p9b_fixtures import applied_context, blocked_context


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        activation_journal_path=None,
        apply_mode="APPLY",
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
def p9b_cli_database(monkeypatch, p9b_database):
    @asynccontextmanager
    async def _session():
        async with p9b_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_rollback_transition_review.get_db_session",
        _session,
    )
    return p9b_database


def _write_evidence(tmp_path, applied):
    path = tmp_path / "apply.json"
    path.write_text(
        json.dumps(export_rollback_transition_apply_json(applied.evidence)), encoding="utf-8"
    )
    return path


@pytest.mark.asyncio
async def test_cli_record_applied(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    code = await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, applied)),
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    assert code == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["stored"] is True
    assert output["apply_mode"] == "APPLY"
    assert output["lineage_row_count"] == 3
    assert output["rollback_executed"] is False


@pytest.mark.asyncio
async def test_cli_record_requires_journal(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    code = await run_cli(_args(record=str(_write_evidence(tmp_path, applied))))
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["error"] == "P9B_ACTIVATION_JOURNAL_REQUIRED"


@pytest.mark.asyncio
async def test_cli_status_unreviewed(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, applied)),
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    capsys.readouterr()
    code = await run_cli(_args(status=applied.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "APPLIED_UNREVIEWED"
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_confirm_creates_candidate(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, applied)),
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    capsys.readouterr()
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": applied.apply_id,
                "operator_name": "alice",
                "decision": "CONFIRM",
                "reason": "rollback request looks right",
            }
        ),
        encoding="utf-8",
    )
    code = await run_cli(_args(review_json=str(review_path)))
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["decision"] == "CONFIRM"

    code = await run_cli(_args(status=applied.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "CONFIRM_ROLLBACK_CANDIDATE"
    assert output["confirm_candidate_count"] == 1


@pytest.mark.asyncio
async def test_cli_dispute_is_non_zero(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, applied)),
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    capsys.readouterr()
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": applied.apply_id,
                "operator_name": "bob",
                "decision": "DISPUTE",
                "reason": "should not have applied",
            }
        ),
        encoding="utf-8",
    )
    await run_cli(_args(review_json=str(review_path)))
    capsys.readouterr()
    code = await run_cli(_args(status=applied.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "APPLIED_DISPUTED"


@pytest.mark.asyncio
async def test_cli_record_blocked_apply(p9b_cli_database, tmp_path, capsys):
    blocked = blocked_context(tmp_path)
    code = await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, blocked)),
            activation_journal_path=str(blocked.ctx.activation_journal),
        )
    )
    assert code == 0
    capsys.readouterr()
    code = await run_cli(_args(status=blocked.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "APPLY_BLOCKED"
    assert output["transition_applied"] is False


@pytest.mark.asyncio
async def test_cli_export_writes_files(p9b_cli_database, tmp_path, capsys):
    applied = applied_context(tmp_path)
    await run_cli(
        _args(
            record=str(_write_evidence(tmp_path, applied)),
            activation_journal_path=str(applied.ctx.activation_journal),
        )
    )
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=applied.apply_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["rollback_transition_persistence"]["rollback_execution_blocked"] is True
    assert "never executes a system rollback" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_not_found(p9b_cli_database, capsys):
    code = await run_cli(_args(status="RTAE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
