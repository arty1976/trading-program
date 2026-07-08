from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_rollback_transition_persistence_contracts import (
    RollbackTransitionPersistenceContractError,
    assert_confirm_rollback_candidate,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_export import (
    export_stored_rollback_transition_json,
    render_stored_rollback_transition_markdown,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_review import (
    submit_rollback_transition_review,
    summarize_rollback_transition_apply,
)
from backend.portfolio.factor_candidate_rollback_transition_repository import (
    RollbackTransitionRepository,
)
from backend.tests.p9b_fixtures import (
    P9B_NOW,
    applied_context,
    blocked_context,
    record_apply,
)


pytestmark = pytest.mark.asyncio


async def _confirmed(session, tmp_path):
    applied = applied_context(tmp_path)
    await record_apply(session, applied)
    await submit_rollback_transition_review(
        session,
        applied.apply_id,
        operator_name="alice",
        decision="CONFIRM",
        reason="rollback request looks right",
        now=P9B_NOW,
    )
    await session.commit()
    return applied, await RollbackTransitionRepository(session).get_apply(applied.apply_id)


async def test_summarize_confirmed(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, stored = await _confirmed(session, tmp_path)
    payload = summarize_rollback_transition_apply(stored)
    assert payload["evidence_status"] == "CONFIRM_ROLLBACK_CANDIDATE"
    assert payload["confirmed"] is True
    assert payload["disputed"] is False
    assert payload["confirm_candidate_count"] == 1
    assert payload["transition_applied"] is True
    assert payload["lineage_length"] == 3
    assert payload["ranking_replacement_blocked"] is True
    assert payload["rollback_executed"] is False


async def test_confirm_candidate_contract_holds(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, stored = await _confirmed(session, tmp_path)
    assert_confirm_rollback_candidate(stored)


async def test_unreviewed_apply_is_not_a_confirm_candidate(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.commit()
        stored = await RollbackTransitionRepository(session).get_apply(applied.apply_id)
    with pytest.raises(RollbackTransitionPersistenceContractError) as exc:
        assert_confirm_rollback_candidate(stored)
    assert "CONFIRM_NOT_READY" in str(exc.value)


async def test_export_json_blocked_pins_and_lineage(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, stored = await _confirmed(session, tmp_path)
    payload = export_stored_rollback_transition_json(stored)
    block = payload["rollback_transition_persistence"]
    assert block["ranking_replacement_blocked"] is True
    assert block["rollback_execution_blocked"] is True
    assert block["rollback_executed"] is False
    assert block["evidence_status"] == "CONFIRM_ROLLBACK_CANDIDATE"
    assert [t["action"] for t in block["lineage"]] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
    ]
    candidate = block["confirm_rollback_candidates"][0]
    assert candidate["proposed_action"] == "CONFIRM_ROLLBACK"
    assert candidate["executed"] is False
    assert candidate["rollback_execution_allowed"] is False
    # The outer P9A payload still records that the journal advanced.
    assert payload["rollback_transition_apply"]["transition_applied"] is True
    assert payload["rollback_executed"] is False


async def test_export_json_is_secret_safe(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, stored = await _confirmed(session, tmp_path)
    text = json.dumps(export_stored_rollback_transition_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_states_no_execution(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, stored = await _confirmed(session, tmp_path)
    markdown = render_stored_rollback_transition_markdown(stored)
    assert "P9B Rollback Transition Persistence Review" in markdown
    assert "CONFIRM_ROLLBACK" in markdown
    assert "never executes a system rollback" in markdown
    assert "Rollback executed: false" in markdown
    assert "REQUEST_ROLLBACK" in markdown


async def test_markdown_for_blocked_apply(p9b_database, tmp_path):
    blocked = blocked_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, blocked)
        await session.commit()
        stored = await RollbackTransitionRepository(session).get_apply(blocked.apply_id)
    markdown = render_stored_rollback_transition_markdown(stored)
    assert "APPLY_BLOCKED" in markdown
    assert "No candidates" in markdown
