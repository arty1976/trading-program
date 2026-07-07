from __future__ import annotations

import copy

import pytest

from backend.portfolio.factor_candidate_shadow_dualwrite_contracts import (
    CandidateShadowDualwriteContractError,
    assert_shadow_daily_comparison_safe,
    assert_shadow_dualwrite_payload_safe,
    assert_shadow_ranking_output_safe,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_daily_comparison_report,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_export import (
    export_shadow_ranking_output_json,
)
from backend.tests.p8v_fixtures import (
    P8V_NOW,
    adopted_record,
    legacy_record,
    shadow_active_state,
)


def _report():
    return build_shadow_daily_comparison_report(
        legacy_record=legacy_record(),
        adopted_record=adopted_record(),
        journal_state=shadow_active_state(),
        now=P8V_NOW,
    )


def test_record_and_report_pass_safety():
    assert_shadow_ranking_output_safe(legacy_record())
    assert_shadow_daily_comparison_safe(_report())


def test_record_fingerprint_tamper_detected():
    record = legacy_record()
    tampered = record.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateShadowDualwriteContractError):
        assert_shadow_ranking_output_safe(tampered)


def test_report_fingerprint_tamper_detected():
    report = _report()
    tampered = report.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateShadowDualwriteContractError):
        assert_shadow_daily_comparison_safe(tampered)


def test_payload_with_true_permission_is_unsafe():
    document = copy.deepcopy(export_shadow_ranking_output_json(legacy_record()))
    document["shadow_ranking_output"]["nested"] = {
        "candidate_selection_replacement_allowed": True
    }
    with pytest.raises(
        CandidateShadowDualwriteContractError, match="P8V_UNSAFE_PAYLOAD"
    ):
        assert_shadow_dualwrite_payload_safe(document)


def test_payload_with_authoritative_flag_is_unsafe():
    document = {"adopted_ranking_authoritative": True}
    with pytest.raises(
        CandidateShadowDualwriteContractError, match="P8V_UNSAFE_PAYLOAD"
    ):
        assert_shadow_dualwrite_payload_safe(document)


def test_clean_payload_is_safe():
    assert_shadow_dualwrite_payload_safe(export_shadow_ranking_output_json(legacy_record()))
