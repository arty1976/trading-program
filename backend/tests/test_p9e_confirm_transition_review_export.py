from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_confirm_transition_persistence_contracts import (
    ConfirmTransitionPersistenceContractError,
    assert_rollback_chain_closed,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_export import (
    export_stored_confirm_transition_json,
    render_stored_confirm_transition_markdown,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
    summarize_confirm_transition_apply,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.tests.p9e_fixtures import (
    P9E_NOW,
    blocked_context,
    closed_context,
    record_apply,
)


pytestmark = pytest.mark.asyncio


async def _stored_closed(p9b_database, p9e_database, tmp_path, *, review: str | None = None):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        if review:
            await submit_confirm_transition_review(
                session,
                closed.apply_id,
                operator_name="alice",
                decision=review,
                reason="post-close review",
                now=P9E_NOW,
            )
        await session.commit()
        return closed, await ConfirmTransitionRepository(session).get_apply(closed.apply_id)


async def test_summarize_closed(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path, review="ACK")
    payload = summarize_confirm_transition_apply(stored)
    assert payload["evidence_status"] == "ROLLBACK_CHAIN_CLOSED"
    assert payload["acknowledged"] is True
    assert payload["disputed"] is False
    assert payload["transition_applied"] is True
    assert payload["resulting_activation_state"] == "ROLLED_BACK"
    assert payload["resulting_output_mode"] == "NONE"
    assert payload["transition_lineage_length"] == 4
    assert payload["authorization_lineage_length"] == 2
    assert payload["approver_names"] == ["alice", "bob"]
    assert payload["carry_through_complete"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["rollback_executed"] is False
    chain = payload["rollback_chain"]
    assert chain["summary_id"].startswith("CDMS-")
    assert chain["monitoring_candidate_id"].startswith("DMRC-")


async def test_chain_closed_contract_holds(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path)
    assert_rollback_chain_closed(stored)


async def test_disputed_close_fails_the_contract(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path, review="DISPUTE")
    assert stored.evidence_status.value == "CLOSE_DISPUTED"
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_rollback_chain_closed(stored)
    assert "CHAIN_NOT_CLOSED" in str(exc.value)


async def test_blocked_close_fails_the_contract(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        await session.commit()
        stored = await ConfirmTransitionRepository(session).get_apply(blocked.apply_id)
    with pytest.raises(ConfirmTransitionPersistenceContractError) as exc:
        assert_rollback_chain_closed(stored)
    assert "CHAIN_NOT_CLOSED" in str(exc.value)


async def test_export_json_blocked_pins_and_lineages(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path, review="ACK")
    payload = export_stored_confirm_transition_json(stored)
    block = payload["confirm_transition_persistence"]
    assert block["ranking_replacement_blocked"] is True
    assert block["rollback_execution_blocked"] is True
    assert block["rollback_executed"] is False
    assert block["evidence_status"] == "ROLLBACK_CHAIN_CLOSED"
    assert [t["action"] for t in block["transition_lineage"]] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
        "CONFIRM_ROLLBACK",
    ]
    assert [a["action"] for a in block["authorization_lineage"]] == ["APPROVE", "APPROVE"]
    assert block["rollback_chain"]["summary_id"].startswith("CDMS-")
    # The outer P9D payload still records that the journal advanced.
    assert payload["confirm_transition_apply"]["transition_applied"] is True
    assert payload["rollback_executed"] is False


async def test_export_json_is_secret_safe(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path)
    text = json.dumps(export_stored_confirm_transition_json(stored)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_shows_chain_and_no_execution(p9b_database, p9e_database, tmp_path):
    _, stored = await _stored_closed(p9b_database, p9e_database, tmp_path, review="ACK")
    markdown = render_stored_confirm_transition_markdown(stored)
    assert "P9E Confirm Transition Persistence Review" in markdown
    assert "Rollback chain carry-through" in markdown
    assert "P8X monitoring summary" in markdown
    assert "P9C authorization lineage" in markdown
    assert "CONFIRM_ROLLBACK" in markdown
    assert "never executes a system rollback" in markdown
    assert "Rollback executed: false" in markdown


async def test_markdown_for_blocked_apply(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        await session.commit()
        stored = await ConfirmTransitionRepository(session).get_apply(blocked.apply_id)
    markdown = render_stored_confirm_transition_markdown(stored)
    assert "CLOSE_BLOCKED" in markdown
    assert "No reviews yet" in markdown
