from __future__ import annotations

import json

from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
    render_candidate_ranking_rollout_markdown,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    build_candidate_ranking_rollout_gate,
)
from backend.tests.p8t_fixtures import P8T_NOW, rollout_context


def _evidence(**config_updates):
    ctx = rollout_context(**config_updates)
    return build_candidate_ranking_rollout_gate(
        ranking_rollout_p8s_source_from_document(ctx.p8s_document),
        ranking_rollout_p8r_execution_from_document(ctx.p8r_document),
        ctx.config,
        now=P8T_NOW,
    )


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


def test_export_shape_and_ranking_blocked_flag():
    payload = export_candidate_ranking_rollout_json(_evidence())
    assert payload["schema_version"] == "p8t.v1"
    assert payload["ranking_application_blocked"] is True
    gate = payload["candidate_ranking_rollout_gate"]
    assert gate["status"] == "RANKING_ROLLOUT_READY_CANDIDATE"
    assert gate["network_calls"] == 0
    assert gate["ranking_application_allowed"] is False
    assert gate["rollback_execution_allowed"] is False


def test_export_is_json_serializable_and_secret_free():
    payload = export_candidate_ranking_rollout_json(_evidence())
    json.dumps(payload)  # must be JSON-serializable
    for text in _string_values(payload):
        lowered = text.lower()
        for marker in _FORBIDDEN:
            assert marker not in lowered, (marker, text)


def test_markdown_contains_status_and_no_submit_notice():
    markdown = render_candidate_ranking_rollout_markdown(_evidence())
    assert "RANKING_ROLLOUT_READY_CANDIDATE" in markdown
    assert "Ranking application allowed: false" in markdown
    assert "NO authority" in markdown
    lowered = markdown.lower()
    for marker in _FORBIDDEN:
        assert marker not in lowered


def test_blocked_export_still_marks_ranking_blocked():
    payload = export_candidate_ranking_rollout_json(_evidence(min_approved_canary_days=20))
    assert payload["ranking_application_blocked"] is True
    assert payload["candidate_ranking_rollout_gate"]["status"] == "RANKING_ROLLOUT_BLOCKED"
