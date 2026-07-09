from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_reset_authorization_export import (
    export_reset_authorization_action_json,
    export_reset_authorization_json,
    export_reset_authorization_state_json,
    render_reset_authorization_markdown,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    build_reset_authorization_action,
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    ResetAuthorizationJournalState,
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationAction,
    ResetAuthorizationLifecycle,
)
from backend.tests.p9h_fixtures import (
    P9H_NOW,
    authorize,
    live_activation_state,
    reset_context,
)


pytestmark = pytest.mark.asyncio


def _authorized(ctx):
    authorize(ctx)
    return evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )


async def test_export_json_blocked_pins(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized(ctx)
    payload = export_reset_authorization_json(evidence)
    assert payload["reset_execution_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["transition_applied"] is False
    assert payload["reset_applied"] is False
    assert payload["rollback_executed"] is False
    inner = payload["reset_authorization"]
    assert inner["status"] == "RESET_AUTHORIZED"
    assert inner["proposed_action"] == "RESET"
    assert inner["reset_applied"] is False


async def test_export_json_is_secret_safe(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized(ctx)
    text = json.dumps(export_reset_authorization_json(evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_action_export_json(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    action = build_reset_authorization_action(
        ctx.close_evidence,
        ResetAuthorizationAction.APPROVE,
        now=P9H_NOW,
        operator_name="alice",
        reason="ok",
        journal_state=ResetAuthorizationJournalState(
            lifecycle=ResetAuthorizationLifecycle.PENDING, action_count=0
        ),
    )
    payload = export_reset_authorization_action_json(action)
    assert payload["reset_execution_blocked"] is True
    assert payload["reset_applied"] is False
    assert payload["reset_authorization_action"]["close_apply_id"] == ctx.close_apply_id


async def test_state_export_json(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    authorize(ctx)
    payload = export_reset_authorization_state_json(
        replay_reset_authorization_journal(ctx.journal_path)
    )
    assert payload["reset_execution_blocked"] is True
    assert payload["reset_authorization_state"]["lifecycle"] == "AUTHORIZED"


async def test_markdown_states_manual_application_only(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = _authorized(ctx)
    markdown = render_reset_authorization_markdown(evidence)
    assert "P9H RESET Authorization" in markdown
    assert "MAY NOW MANUALLY run" in markdown
    assert "ROLLED_BACK -> DISABLED" in markdown
    assert "does not apply that transition" in markdown
    assert "P8X monitoring summary" in markdown
    assert "Reset applied: false" in markdown
    assert "alice" in markdown and "bob" in markdown


async def test_markdown_for_unauthorized(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await reset_context(session, tmp_path)
    evidence = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9H_NOW,
    )
    markdown = render_reset_authorization_markdown(evidence)
    assert "NOT authorized" in markdown
