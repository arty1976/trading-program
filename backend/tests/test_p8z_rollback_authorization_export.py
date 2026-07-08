from __future__ import annotations

import json

from backend.portfolio.factor_candidate_rollback_authorization_export import (
    export_request_rollback_authorization_json,
    export_rollback_authorization_state_json,
    render_request_rollback_authorization_markdown,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    evaluate_request_rollback_authorization,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.tests.p8z_fixtures import (
    P8Z_NOW,
    authorize,
    matching_activation_state,
    rollback_candidate,
)


def _authorized(tmp_path):
    path = tmp_path / "authorization.jsonl"
    candidate = rollback_candidate()
    authorize(path, candidate)
    evidence = evaluate_request_rollback_authorization(
        candidate,
        replay_rollback_authorization_journal(path),
        matching_activation_state(candidate),
        now=P8Z_NOW,
    )
    return path, candidate, evidence


def test_export_json_blocked_pins(tmp_path):
    _, _, evidence = _authorized(tmp_path)
    payload = export_request_rollback_authorization_json(evidence)
    assert payload["rollback_execution_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["transition_applied"] is False
    assert payload["rollback_executed"] is False
    inner = payload["request_rollback_authorization"]
    assert inner["status"] == "REQUEST_ROLLBACK_AUTHORIZED"
    assert inner["authorized_action"] == "REQUEST_ROLLBACK"


def test_export_json_is_secret_safe(tmp_path):
    _, _, evidence = _authorized(tmp_path)
    text = json.dumps(export_request_rollback_authorization_json(evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


def test_export_state_json(tmp_path):
    path, _, _ = _authorized(tmp_path)
    payload = export_rollback_authorization_state_json(
        replay_rollback_authorization_journal(path)
    )
    assert payload["rollback_execution_blocked"] is True
    assert payload["transition_applied"] is False
    assert payload["rollback_authorization_state"]["lifecycle"] == "AUTHORIZED"


def test_markdown_states_manual_application_only(tmp_path):
    _, _, evidence = _authorized(tmp_path)
    markdown = render_request_rollback_authorization_markdown(evidence)
    assert "P8Z REQUEST_ROLLBACK Authorization" in markdown
    assert "MAY NOW MANUALLY run" in markdown
    assert "does not apply that transition" in markdown
    assert "Rollback execution allowed: false" in markdown
    assert "alice" in markdown and "bob" in markdown


def test_markdown_for_unauthorized(tmp_path):
    path = tmp_path / "authorization.jsonl"
    candidate = rollback_candidate()
    evidence = evaluate_request_rollback_authorization(
        candidate,
        replay_rollback_authorization_journal(path),
        matching_activation_state(candidate),
        now=P8Z_NOW,
    )
    markdown = render_request_rollback_authorization_markdown(evidence)
    assert "NOT authorized" in markdown
    assert "No approvals yet" in markdown
