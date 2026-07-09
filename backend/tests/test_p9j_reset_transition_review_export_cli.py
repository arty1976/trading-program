from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager
from datetime import datetime

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_reset_transition_export import (
    export_reset_transition_apply_json,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_contracts import (
    ResetTransitionPersistenceContractError,
    assert_reset_cycle_closed,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_export import (
    export_stored_reset_transition_json,
    render_stored_reset_transition_markdown,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_review import (
    submit_reset_transition_review,
    summarize_reset_transition_apply,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)
from backend.portfolio.run_factor_candidate_reset_transition_review import run_cli
from backend.tests.p9j_fixtures import (
    P9J_NOW,
    applied_reset_context,
    blocked_reset_context,
    record_reset_apply,
)


pytestmark = pytest.mark.asyncio


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        activation_journal_path=None,
        authorization_journal_path=None,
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


def _write_evidence(tmp_path, item):
    path = tmp_path / "reset-apply.json"
    path.write_text(
        json.dumps(export_reset_transition_apply_json(item.evidence)),
        encoding="utf-8",
    )
    return path


def _record_args(tmp_path, item):
    return _args(
        record=str(_write_evidence(tmp_path, item)),
        activation_journal_path=str(item.activation_journal),
        authorization_journal_path=str(item.authorization_journal),
    )


@pytest_asyncio.fixture
async def cli_db(monkeypatch, p9j_database):
    @asynccontextmanager
    async def _session():
        async with p9j_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_reset_transition_review.get_db_session",
        _session,
    )

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return P9J_NOW if tz is None else P9J_NOW.astimezone(tz)

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_reset_transition_review.datetime",
        _FrozenDatetime,
    )
    return p9j_database


async def _stored_closed(p9j_database, tmp_path, *, review: str | None = None):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        if review:
            await submit_reset_transition_review(
                session,
                item.apply_id,
                operator_name="alice",
                decision=review,
                reason="post-reset review",
                now=P9J_NOW,
            )
        await session.commit()
        stored = await ResetTransitionRepository(session).get_apply(item.apply_id)
        return item, stored


async def test_summarize_reset_cycle_closed(p9j_database, tmp_path):
    _, stored = await _stored_closed(p9j_database, tmp_path, review="ACK")
    payload = summarize_reset_transition_apply(stored)
    assert payload["evidence_status"] == "RESET_CYCLE_CLOSED"
    assert payload["acknowledged"] is True
    assert payload["disputed"] is False
    assert payload["transition_applied"] is True
    assert payload["reset_applied"] is True
    assert payload["resulting_activation_state"] == "DISABLED"
    assert payload["resulting_output_mode"] == "NONE"
    assert payload["transition_lineage_length"] == 5
    assert payload["authorization_lineage_length"] == 2
    assert payload["order_oms_kis_calls"] == 0
    assert payload["rollback_executed"] is False


async def test_reset_cycle_closed_contract_holds(p9j_database, tmp_path):
    _, stored = await _stored_closed(p9j_database, tmp_path)
    assert_reset_cycle_closed(stored)


async def test_disputed_reset_fails_the_contract(p9j_database, tmp_path):
    _, stored = await _stored_closed(p9j_database, tmp_path, review="DISPUTE")
    assert stored.evidence_status.value == "RESET_CLOSE_DISPUTED"
    with pytest.raises(ResetTransitionPersistenceContractError) as exc:
        assert_reset_cycle_closed(stored)
    assert "RESET_CYCLE_NOT_CLOSED" in str(exc.value)


async def test_export_json_and_markdown(p9j_database, tmp_path):
    _, stored = await _stored_closed(p9j_database, tmp_path, review="ACK")
    payload = export_stored_reset_transition_json(stored)
    block = payload["reset_transition_persistence"]
    assert block["evidence_status"] == "RESET_CYCLE_CLOSED"
    assert block["rollback_executed"] is False
    assert block["ranking_replacement_blocked"] is True
    assert block["order_oms_kis_calls"] == 0
    assert [t["action"] for t in block["transition_lineage"]][-2:] == [
        "CONFIRM_ROLLBACK",
        "RESET",
    ]
    assert [a["action"] for a in block["authorization_lineage"]] == [
        "APPROVE",
        "APPROVE",
    ]
    markdown = render_stored_reset_transition_markdown(stored)
    assert "P9J RESET Transition Persistence Review" in markdown
    assert "Reset chain carry-through" in markdown
    assert "P9H authorization lineage" in markdown
    assert "RESET_CYCLE_CLOSED" in markdown
    assert "never executes a rollback" in markdown


async def test_export_json_is_secret_safe(p9j_database, tmp_path):
    _, stored = await _stored_closed(p9j_database, tmp_path)
    text = json.dumps(export_stored_reset_transition_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_cli_record_closed(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
    code = await run_cli(_record_args(tmp_path, item))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["stored"] is True
    assert output["transition_lineage_row_count"] == 5
    assert output["authorization_lineage_row_count"] == 2
    assert output["rollback_executed"] is False
    assert output["order_oms_kis_calls"] == 0


async def test_cli_status_closed(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    code = await run_cli(_args(status=item.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["evidence_status"] == "RESET_CYCLE_CLOSED"
    assert output["carry_through_complete"] is True
    assert output["ranking_replacement_blocked"] is True


async def test_cli_dispute_is_non_zero(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": item.apply_id,
                "operator_name": "bob",
                "decision": "DISPUTE",
                "reason": "should not have closed",
            }
        ),
        encoding="utf-8",
    )
    await run_cli(_args(review_json=str(review_path)))
    capsys.readouterr()
    code = await run_cli(_args(status=item.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "RESET_CLOSE_DISPUTED"


async def test_cli_record_blocked(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await blocked_reset_context(session, tmp_path)
    code = await run_cli(_record_args(tmp_path, item))
    assert code == 0
    capsys.readouterr()
    code = await run_cli(_args(status=item.apply_id))
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["evidence_status"] == "RESET_CLOSE_BLOCKED"
    assert output["transition_applied"] is False


async def test_cli_export_writes_files(cli_db, tmp_path, capsys):
    async with cli_db["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
    await run_cli(_record_args(tmp_path, item))
    capsys.readouterr()
    out_json = tmp_path / "out.json"
    out_md = tmp_path / "out.md"
    code = await run_cli(
        _args(export=item.apply_id, output_json=str(out_json), output_md=str(out_md))
    )
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["reset_transition_persistence"]["order_oms_kis_calls"] == 0
    assert "never executes a rollback" in out_md.read_text(encoding="utf-8")


async def test_cli_status_not_found(cli_db, capsys):
    code = await run_cli(_args(status="RSTE-" + "0" * 24))
    assert code == 2
    assert json.loads(capsys.readouterr().out.strip())["status"] == "NOT_FOUND"
