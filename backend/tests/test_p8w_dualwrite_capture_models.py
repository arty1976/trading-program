from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION,
    LegacyCaptureSource,
    candidate_dualwrite_capture_fingerprint,
    dualwrite_capture_input_fingerprint,
)
from backend.tests.p8w_fixtures import capture_rows, run_capture


def test_schema_version_and_sources():
    assert CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION == "p8w.v1"
    assert {item.value for item in LegacyCaptureSource} == {
        "P5C_ENGINE_OUTPUT",
        "P5C_COMPOSITE_PROXY",
    }


def test_capture_id_binds_to_fingerprint(tmp_path):
    evidence, _ = run_capture(tmp_path)
    assert evidence.capture_id == "CDWC-" + evidence.output_fingerprint[:24]
    assert (
        candidate_dualwrite_capture_fingerprint(evidence) == evidence.output_fingerprint
    )


def test_input_fingerprint_is_order_independent():
    rows = capture_rows()
    assert dualwrite_capture_input_fingerprint(rows) == (
        dualwrite_capture_input_fingerprint(list(reversed(rows)))
    )


def test_capture_flags_pinned(tmp_path):
    evidence, _ = run_capture(tmp_path)
    assert evidence.legacy_selection_unchanged is True
    for field in (
        "candidate_selection_replacement_allowed",
        "adopted_ranking_authoritative",
        "ranking_application_allowed",
        "target_weight_replacement_allowed",
        "order_intent_allowed",
        "paper_order_allowed",
        "oms_draft_allowed",
        "kis_path_allowed",
        "kis_real_order_enabled",
        "rollback_execution_allowed",
        "submitted",
    ):
        assert getattr(evidence, field) is False, field
    assert evidence.network_calls == 0


def test_model_rejects_tamper(tmp_path):
    evidence, _ = run_capture(tmp_path)
    payload = evidence.model_dump(mode="python")
    payload["row_count"] += 1
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        type(evidence).model_validate(payload)


def test_model_rejects_report_status_inconsistency(tmp_path):
    evidence, _ = run_capture(tmp_path)
    payload = evidence.model_dump(mode="python")
    payload["comparison_status"] = None  # report id still set
    with pytest.raises(ValidationError, match="set together"):
        type(evidence).model_validate(payload)


def test_model_rejects_same_record_ids(tmp_path):
    evidence, _ = run_capture(tmp_path)
    payload = evidence.model_dump(mode="python")
    payload["adopted_record_id"] = payload["legacy_record_id"]
    with pytest.raises(ValidationError, match="must differ"):
        type(evidence).model_validate(payload)
