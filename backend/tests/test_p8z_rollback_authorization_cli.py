from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.run_factor_candidate_rollback_authorization import run_cli
from backend.tests.p8y_fixtures import P8Y_NOW, breach_summary, record_summary
from backend.tests.p8z_fixtures import matching_activation_state


def _args(**overrides) -> Namespace:
    base = dict(
        summary_id=None,
        candidate_id=None,
        journal_path=None,
        activation_journal_path=None,
        action=None,
        operator=None,
        reason=None,
        policy_json=None,
        status=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p8y_database, tmp_path):
    """A P8Y ROLLBACK_REVIEW_CANDIDATE in the DB plus a stubbed P8U journal."""
    summary = breach_summary()
    async with p8y_database["factory"]() as session:
        await record_summary(session, summary)
        repository = CandidateDailyMonitoringRepository(session)
        await repository.record_review(
            summary.summary_id,
            operator_name="alice",
            decision="ESCALATE",
            reason="breach needs rollback review",
            now=P8Y_NOW,
        )
        await session.commit()
        stored = await repository.get_summary(summary.summary_id)
    candidate = stored.rollback_candidates[0]

    @asynccontextmanager
    async def _session():
        async with p8y_database["factory"]() as session:
            yield session

    module = "backend.portfolio.run_factor_candidate_rollback_authorization."
    monkeypatch.setattr(module + "get_db_session", _session)
    monkeypatch.setattr(
        module + "replay_ranking_activation_journal",
        lambda _path: matching_activation_state(candidate),
    )
    return {
        "summary_id": summary.summary_id,
        "candidate": candidate,
        "journal": str(tmp_path / "authorization.jsonl"),
        "activation_journal": str(tmp_path / "activation.jsonl"),
    }


def _base(seeded, **overrides):
    args = dict(summary_id=seeded["summary_id"], journal_path=seeded["journal"])
    args.update(overrides)
    return _args(**args)


@pytest.mark.asyncio
async def test_cli_status_pending_before_approvals(seeded, capsys):
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert output["status"] == "AUTHORIZATION_PENDING"
    assert output["approval_count"] == 0
    assert output["transition_applied"] is False


@pytest.mark.asyncio
async def test_cli_two_approvals_authorize(seeded, capsys):
    for operator in ("alice", "bob"):
        code = await run_cli(
            _base(seeded, action="APPROVE", operator=operator, reason="rollback needed")
        )
        assert code == 0
        assert json.loads(capsys.readouterr().out.strip())["transition_applied"] is False

    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["status"] == "REQUEST_ROLLBACK_AUTHORIZED"
    assert output["approval_count"] == 2
    assert output["activation_binding_verified"] is True
    assert output["rollback_executed"] is False
    assert output["ranking_replacement_blocked"] is True


@pytest.mark.asyncio
async def test_cli_reject_is_non_zero(seeded, capsys):
    code = await run_cli(
        _base(seeded, action="REJECT", operator="alice", reason="false alarm")
    )
    assert code == 0
    capsys.readouterr()
    code = await run_cli(
        _base(seeded, status=True, activation_journal_path=seeded["activation_journal"])
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["status"] == "AUTHORIZATION_REJECTED"


@pytest.mark.asyncio
async def test_cli_duplicate_approver_errors(seeded, capsys):
    await run_cli(_base(seeded, action="APPROVE", operator="alice", reason="ok"))
    capsys.readouterr()
    code = await run_cli(_base(seeded, action="APPROVE", operator="alice", reason="again"))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert "DUPLICATE_APPROVER" in output["reason"]


@pytest.mark.asyncio
async def test_cli_export_writes_files(seeded, tmp_path, capsys):
    for operator in ("alice", "bob"):
        await run_cli(_base(seeded, action="APPROVE", operator=operator, reason="ok"))
    capsys.readouterr()
    out_json = tmp_path / "auth.json"
    out_md = tmp_path / "auth.md"
    code = await run_cli(
        _base(
            seeded,
            status=True,
            activation_journal_path=seeded["activation_journal"],
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["rollback_execution_blocked"] is True
    assert exported["transition_applied"] is False
    assert "MAY NOW MANUALLY run" in out_md.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_cli_status_requires_activation_journal(seeded, capsys):
    code = await run_cli(_base(seeded, status=True))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert output["error"] == "P8Z_ACTIVATION_JOURNAL_REQUIRED"


@pytest.mark.asyncio
async def test_cli_missing_summary_errors(seeded, capsys):
    code = await run_cli(
        _args(
            summary_id="CDMS-" + "0" * 24,
            journal_path=seeded["journal"],
            status=True,
            activation_journal_path=seeded["activation_journal"],
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert "P8Z_SUMMARY_NOT_FOUND" in output["reason"]
