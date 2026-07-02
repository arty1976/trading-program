from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_contracts import (
    VirtualRiskPolicyContractError,
    assert_risk_policy_evidence_safe,
    assert_risk_policy_ready,
    export_risk_policy_json,
    render_risk_policy_markdown,
    risk_policy_design_source_from_export,
    risk_policy_design_source_from_stored,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8c_fixtures import (
    complete_policy,
    ready_design_document,
    ready_design_source,
    ready_stored_design,
)


def test_p8b_export_round_trip_preserves_ready_source():
    source = risk_policy_design_source_from_export(ready_design_document())
    assert source.design_status.value == "READY_FOR_IMPLEMENTATION"
    assert source.active_head is True


def test_p8b_stored_design_converts_without_file_round_trip():
    source = risk_policy_design_source_from_stored(ready_stored_design())
    assert source.design_status.value == "READY_FOR_IMPLEMENTATION"
    assert source.active_head is True


@pytest.mark.parametrize(
    "field",
    [
        "virtual_execution_allowed",
        "order_submission_allowed",
        "hashkey_allowed",
        "signing_allowed",
        "cash_order_allowed",
        "oms_submit_allowed",
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
def test_true_permission_or_runtime_flag_is_rejected(field):
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(), now=P7I_NOW
    ).model_copy(update={field: True})
    with pytest.raises(VirtualRiskPolicyContractError, match="UNSAFE"):
        assert_risk_policy_evidence_safe(evidence)


@pytest.mark.parametrize(
    "unsafe",
    [
        {"raw_payload": {"value": "x"}},
        {"account_no": "00000000"},
        {"api_token": "x"},
        {"app_secret": "x"},
        {"hashkey": "x"},
        {"tr_id": "x"},
        {"broker_order_id": "x"},
    ],
)
def test_unsafe_design_export_field_is_rejected(unsafe):
    document = ready_design_document()
    document.update(unsafe)
    with pytest.raises(VirtualRiskPolicyContractError, match="UNSAFE"):
        risk_policy_design_source_from_export(document)


def test_json_and_markdown_export_are_secret_safe():
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(), now=P7I_NOW
    )
    payload = export_risk_policy_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_risk_policy_markdown(evidence)
    for forbidden in (
        "broker_order_id",
        "account_no",
        "raw_payload",
        '"tr_id"',
    ):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert_risk_policy_ready(evidence)
