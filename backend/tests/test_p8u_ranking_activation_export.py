from __future__ import annotations

import json

from backend.portfolio.factor_candidate_ranking_activation_export import (
    export_ranking_activation_state_json,
    export_ranking_activation_transition_json,
    render_ranking_activation_markdown,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    replay_ranking_activation_journal,
)
from backend.tests.p8u_fixtures import FULL_LIFECYCLE, transition_chain


_FORBIDDEN = (
    "account",
    "token",
    "secret",
    "hashkey",
    "tr_id",
    "broker_order_id",
    "password",
)


def _string_values(value):
    """Yield only the string *values* (never keys) of a nested structure."""
    if isinstance(value, dict):
        for nested in value.values():
            yield from _string_values(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _string_values(item)
    elif isinstance(value, str):
        yield value


def test_transition_export_shape_and_blocked_flags():
    evidence = transition_chain(FULL_LIFECYCLE)[1]  # SHADOW_ACTIVE
    payload = export_ranking_activation_transition_json(evidence)
    assert payload["schema_version"] == "p8u.v1"
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["ranking_application_blocked"] is True
    assert payload["rollback_execution_blocked"] is True
    record = payload["ranking_rollout_activation_transition"]
    assert record["to_state"] == "SHADOW_ACTIVE"
    assert record["output_mode"] == "DUAL_WRITE_SHADOW"
    assert record["candidate_selection_replacement_allowed"] is False
    assert record["adopted_ranking_authoritative"] is False
    assert record["network_calls"] == 0


def test_transition_export_is_json_serializable_and_secret_free():
    for evidence in transition_chain(FULL_LIFECYCLE):
        payload = export_ranking_activation_transition_json(evidence)
        json.dumps(payload)
        for text in _string_values(payload):
            lowered = text.lower()
            for marker in _FORBIDDEN:
                assert marker not in lowered, (marker, text)


def test_state_export_shape(tmp_path):
    journal = tmp_path / "journal.jsonl"
    for evidence in transition_chain(FULL_LIFECYCLE)[:2]:
        append_ranking_activation_transition(journal, evidence)
    state = replay_ranking_activation_journal(journal)
    payload = export_ranking_activation_state_json(state)
    assert payload["schema_version"] == "p8u.v1"
    assert payload["candidate_selection_replacement_blocked"] is True
    record = payload["ranking_rollout_activation_state"]
    assert record["current_state"] == "SHADOW_ACTIVE"
    assert record["transition_count"] == 2


def test_markdown_contains_transition_and_notice():
    evidence = transition_chain(FULL_LIFECYCLE)[1]
    markdown = render_ranking_activation_markdown(evidence)
    assert "ACTIVATE_SHADOW" in markdown
    assert "DRY_RUN_ARMED -> SHADOW_ACTIVE" in markdown
    assert "Candidate selection replacement allowed: false" in markdown
    assert "state-machine evidence only" in markdown
    assert "risk-op" in markdown  # co-signing operator listed
    lowered = markdown.lower()
    for marker in _FORBIDDEN:
        assert marker not in lowered
