from __future__ import annotations

import json

from backend.portfolio.factor_candidate_daily_capture_export import (
    export_daily_capture_monitoring_json,
    render_daily_capture_monitoring_markdown,
)
from backend.tests.p8x_fixtures import DAY_1, DAY_2, DAY_3, run_monitoring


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
    if isinstance(value, dict):
        for nested in value.values():
            yield from _string_values(nested)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _string_values(item)
    elif isinstance(value, str):
        yield value


def test_export_shape_and_pins(tmp_path):
    payload = export_daily_capture_monitoring_json(run_monitoring(tmp_path))
    assert payload["schema_version"] == "p8x.v1"
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["ranking_application_blocked"] is True
    summary = payload["daily_capture_monitoring_summary"]
    assert summary["monitoring_status"] == "MONITORING_OK"
    assert summary["adopted_ranking_authoritative"] is False
    assert summary["network_calls"] == 0


def test_export_json_serializable_and_secret_free(tmp_path):
    payload = export_daily_capture_monitoring_json(
        run_monitoring(tmp_path, expected_trading_days=[DAY_1, DAY_2, DAY_3])
    )
    json.dumps(payload)
    for text in _string_values(payload):
        lowered = text.lower()
        for marker in _FORBIDDEN:
            assert marker not in lowered, (marker, text)


def test_markdown_content(tmp_path):
    summary = run_monitoring(tmp_path, expected_trading_days=[DAY_1, DAY_2, DAY_3])
    markdown = render_daily_capture_monitoring_markdown(summary)
    assert summary.summary_id in markdown
    assert "MONITORING_ATTENTION" in markdown  # DAY_3 missing
    assert "Trading days" in markdown
    assert "Candidate selection replacement allowed: false" in markdown
    assert "remains the legacy" in markdown
    lowered = markdown.lower()
    for marker in _FORBIDDEN:
        assert marker not in lowered
