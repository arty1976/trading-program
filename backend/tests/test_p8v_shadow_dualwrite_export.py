from __future__ import annotations

import json

from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_daily_comparison_report,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_export import (
    export_shadow_daily_comparison_json,
    export_shadow_ranking_output_json,
    render_shadow_daily_comparison_markdown,
)
from backend.tests.p8v_fixtures import (
    P8V_NOW,
    adopted_record,
    divergent_adopted_record,
    legacy_record,
    shadow_active_state,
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


def _report(adopted=None):
    return build_shadow_daily_comparison_report(
        legacy_record=legacy_record(),
        adopted_record=adopted if adopted is not None else adopted_record(),
        journal_state=shadow_active_state(),
        now=P8V_NOW,
    )


def test_record_export_shape():
    payload = export_shadow_ranking_output_json(legacy_record())
    assert payload["schema_version"] == "p8v.v1"
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["ranking_application_blocked"] is True
    record = payload["shadow_ranking_output"]
    assert record["side"] == "LEGACY"
    assert record["entry_count"] == 10
    assert record["adopted_ranking_authoritative"] is False


def test_report_export_shape():
    payload = export_shadow_daily_comparison_json(_report())
    assert payload["schema_version"] == "p8v.v1"
    assert payload["rollback_execution_blocked"] is True
    report = payload["shadow_daily_comparison_report"]
    assert report["status"] == "SHADOW_COMPARED"
    assert report["top_n_overlap_ratio"] == "0.9000"
    assert report["candidate_selection_replacement_allowed"] is False


def test_exports_json_serializable_and_secret_free():
    for payload in (
        export_shadow_ranking_output_json(legacy_record()),
        export_shadow_daily_comparison_json(_report(divergent_adopted_record())),
    ):
        json.dumps(payload)
        for text in _string_values(payload):
            lowered = text.lower()
            for marker in _FORBIDDEN:
                assert marker not in lowered, (marker, text)


def test_markdown_clean_and_breach():
    clean = render_shadow_daily_comparison_markdown(_report())
    assert "SHADOW_COMPARED" in clean
    assert "- none" in clean
    assert "review recommendation only" in clean
    breach = render_shadow_daily_comparison_markdown(_report(divergent_adopted_record()))
    assert "SHADOW_BREACH_CANDIDATE" in breach
    assert "P8V_TOP_N_OVERLAP_BREACH_CANDIDATE" in breach
    assert "Candidate selection replacement allowed: false" in breach
    lowered = breach.lower()
    for marker in _FORBIDDEN:
        assert marker not in lowered
