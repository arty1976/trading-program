from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_export import (
    export_confirm_authorization_state_json,
    export_confirm_rollback_authorization_json,
    render_confirm_rollback_authorization_markdown,
)
from backend.portfolio.factor_candidate_confirm_authorization_gate import (
    evaluate_confirm_rollback_authorization,
)
from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    replay_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    ConfirmRollbackAuthorizationEvidence,
)
from backend.tests.p9c_fixtures import (
    P9C_NOW,
    activation_state,
    authorize,
    confirm_candidate_context,
)


def _authorized(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    authorize(ctx.authorization_journal, ctx.candidate)
    evidence = evaluate_confirm_rollback_authorization(
        ctx.candidate,
        replay_confirm_authorization_journal(ctx.authorization_journal),
        activation_state(ctx),
        now=P9C_NOW,
    )
    return ctx, evidence


def test_authorization_identifier_and_tamper(tmp_path):
    _, evidence = _authorized(tmp_path)
    assert evidence.authorization_id.startswith("CFAE-")
    assert len(evidence.authorization_id) == 29
    data = evidence.model_dump(mode="python")
    data["approval_count"] = 5
    with pytest.raises(ValueError):
        ConfirmRollbackAuthorizationEvidence.model_validate(data)


def test_authorized_status_requires_verified_binding(tmp_path):
    _, evidence = _authorized(tmp_path)
    data = evidence.model_dump(mode="python")
    data["activation_binding_verified"] = False
    with pytest.raises(ValueError):
        ConfirmRollbackAuthorizationEvidence.model_validate(data)


def test_authorized_status_requires_rollback_requested_state(tmp_path):
    _, evidence = _authorized(tmp_path)
    data = evidence.model_dump(mode="python")
    data["activation_state"] = "SHADOW_ACTIVE"
    with pytest.raises(ValueError):
        ConfirmRollbackAuthorizationEvidence.model_validate(data)


def test_export_json_blocked_pins(tmp_path):
    _, evidence = _authorized(tmp_path)
    payload = export_confirm_rollback_authorization_json(evidence)
    assert payload["rollback_execution_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["transition_applied"] is False
    assert payload["rollback_executed"] is False
    inner = payload["confirm_rollback_authorization"]
    assert inner["status"] == "CONFIRM_ROLLBACK_AUTHORIZED"
    assert inner["authorized_action"] == "CONFIRM_ROLLBACK"
    assert inner["transition_applied"] is False


def test_export_json_is_secret_safe(tmp_path):
    _, evidence = _authorized(tmp_path)
    text = json.dumps(export_confirm_rollback_authorization_json(evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


def test_export_state_json(tmp_path):
    ctx, _ = _authorized(tmp_path)
    payload = export_confirm_authorization_state_json(
        replay_confirm_authorization_journal(ctx.authorization_journal)
    )
    assert payload["rollback_execution_blocked"] is True
    assert payload["rollback_executed"] is False
    assert payload["confirm_authorization_state"]["lifecycle"] == "AUTHORIZED"


def test_markdown_states_manual_application_only(tmp_path):
    _, evidence = _authorized(tmp_path)
    markdown = render_confirm_rollback_authorization_markdown(evidence)
    assert "P9C CONFIRM_ROLLBACK Authorization" in markdown
    assert "MAY NOW MANUALLY run" in markdown
    assert "does not execute a system" in markdown
    assert "Rollback executed: false" in markdown
    assert "ROLLBACK_REQUESTED -> ROLLED_BACK" in markdown
    assert "alice" in markdown and "bob" in markdown


def test_markdown_for_unauthorized(tmp_path):
    ctx = confirm_candidate_context(tmp_path)
    evidence = evaluate_confirm_rollback_authorization(
        ctx.candidate,
        replay_confirm_authorization_journal(ctx.authorization_journal),
        activation_state(ctx),
        now=P9C_NOW,
    )
    markdown = render_confirm_rollback_authorization_markdown(evidence)
    assert "NOT authorized" in markdown
    assert "No approvals yet" in markdown
