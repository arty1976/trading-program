from __future__ import annotations

import copy

import pytest

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    CandidateDailyCaptureContractError,
    assert_daily_capture_monitoring_safe,
    assert_daily_capture_payload_safe,
)
from backend.portfolio.factor_candidate_daily_capture_export import (
    export_daily_capture_monitoring_json,
)
from backend.tests.p8x_fixtures import run_monitoring


def test_valid_summary_passes(tmp_path):
    assert_daily_capture_monitoring_safe(run_monitoring(tmp_path))


def test_fingerprint_tamper_detected(tmp_path):
    summary = run_monitoring(tmp_path)
    tampered = summary.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateDailyCaptureContractError):
        assert_daily_capture_monitoring_safe(tampered)


def test_payload_true_permission_is_unsafe(tmp_path):
    document = copy.deepcopy(export_daily_capture_monitoring_json(run_monitoring(tmp_path)))
    document["daily_capture_monitoring_summary"]["nested"] = {
        "ranking_replacement_allowed": True
    }
    with pytest.raises(CandidateDailyCaptureContractError, match="P8X_UNSAFE_PAYLOAD"):
        assert_daily_capture_payload_safe(document)


def test_authoritative_flag_unsafe():
    with pytest.raises(CandidateDailyCaptureContractError, match="P8X_UNSAFE_PAYLOAD"):
        assert_daily_capture_payload_safe({"adopted_ranking_authoritative": True})


def test_clean_export_payload_safe(tmp_path):
    assert_daily_capture_payload_safe(
        export_daily_capture_monitoring_json(run_monitoring(tmp_path))
    )
