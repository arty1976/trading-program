from __future__ import annotations

import copy

import pytest

from backend.portfolio.factor_candidate_dualwrite_capture_contracts import (
    CandidateDualwriteCaptureContractError,
    assert_dualwrite_capture_payload_safe,
    assert_dualwrite_capture_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_export import (
    export_dualwrite_capture_json,
)
from backend.tests.p8w_fixtures import run_capture


def test_valid_capture_passes(tmp_path):
    evidence, _ = run_capture(tmp_path)
    assert_dualwrite_capture_safe(evidence)


def test_fingerprint_tamper_detected(tmp_path):
    evidence, _ = run_capture(tmp_path)
    tampered = evidence.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateDualwriteCaptureContractError):
        assert_dualwrite_capture_safe(tampered)


def test_payload_with_true_permission_is_unsafe(tmp_path):
    evidence, _ = run_capture(tmp_path)
    document = copy.deepcopy(export_dualwrite_capture_json(evidence))
    document["p5c_dualwrite_capture"]["nested"] = {"kis_path_allowed": True}
    with pytest.raises(
        CandidateDualwriteCaptureContractError, match="P8W_UNSAFE_PAYLOAD"
    ):
        assert_dualwrite_capture_payload_safe(document)


def test_authoritative_flag_is_unsafe():
    with pytest.raises(
        CandidateDualwriteCaptureContractError, match="P8W_UNSAFE_PAYLOAD"
    ):
        assert_dualwrite_capture_payload_safe({"adopted_ranking_authoritative": True})


def test_clean_export_payload_is_safe(tmp_path):
    evidence, _ = run_capture(tmp_path)
    assert_dualwrite_capture_payload_safe(export_dualwrite_capture_json(evidence))
