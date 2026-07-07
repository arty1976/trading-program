from __future__ import annotations

import json

from backend.portfolio.factor_candidate_dualwrite_capture_export import (
    export_dualwrite_capture_json,
    render_dualwrite_capture_markdown,
)
from backend.tests.p8w_fixtures import run_capture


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


def test_export_shape_and_pins(tmp_path):
    evidence, _ = run_capture(tmp_path)
    payload = export_dualwrite_capture_json(evidence)
    assert payload["schema_version"] == "p8w.v1"
    assert payload["legacy_selection_authoritative"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["ranking_application_blocked"] is True
    assert payload["rollback_execution_blocked"] is True
    record = payload["p5c_dualwrite_capture"]
    assert record["legacy_selection_unchanged"] is True
    assert record["adopted_ranking_authoritative"] is False
    assert record["kis_path_allowed"] is False
    assert record["network_calls"] == 0


def test_export_json_serializable_and_secret_free(tmp_path):
    evidence, _ = run_capture(tmp_path)
    payload = export_dualwrite_capture_json(evidence)
    json.dumps(payload)
    for text in _string_values(payload):
        lowered = text.lower()
        for marker in _FORBIDDEN:
            assert marker not in lowered, (marker, text)


def test_markdown_content(tmp_path):
    evidence, _ = run_capture(tmp_path)
    markdown = render_dualwrite_capture_markdown(evidence)
    assert evidence.capture_id in markdown
    assert "Legacy selection unchanged: true" in markdown
    assert "Adopted ranking authoritative: false" in markdown
    assert "KIS path allowed: false" in markdown
    assert "remains the legacy output" in markdown
    lowered = markdown.lower()
    for marker in _FORBIDDEN:
        assert marker not in lowered


def test_markdown_skipped_comparison(tmp_path):
    evidence, _ = run_capture(tmp_path, run_compare=False)
    markdown = render_dualwrite_capture_markdown(evidence)
    assert "**SKIPPED**" in markdown
