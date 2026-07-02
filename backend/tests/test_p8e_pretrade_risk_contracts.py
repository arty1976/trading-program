from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    VirtualPretradeRiskContractError,
    active_risk_policy_source_from_export,
    assert_pretrade_risk_evidence_safe,
    assert_pretrade_risk_pass,
    export_pretrade_risk_json,
    render_pretrade_risk_markdown,
)
from backend.tests.p8e_fixtures import (
    active_policy_export_document,
    candidate_draft,
    evaluate,
    passing_context,
)


def test_source_from_export_round_trip_is_active():
    document = active_policy_export_document()
    source = active_risk_policy_source_from_export(document)
    assert source.lifecycle_status.value == "ACTIVE_READY_CANDIDATE"
    assert source.policy_id == document["summary"]["policy_id"]


@pytest.mark.parametrize("lifecycle", ["REVOKED", "SUPERSEDED"])
def test_source_from_export_blocks_non_active(lifecycle):
    document = active_policy_export_document(policy_status=lifecycle)
    with pytest.raises(VirtualPretradeRiskContractError, match="NOT_ACTIVE"):
        active_risk_policy_source_from_export(document)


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
def test_source_from_export_rejects_unsafe_field(unsafe):
    document = active_policy_export_document()
    document.update(unsafe)
    with pytest.raises(VirtualPretradeRiskContractError, match="UNSAFE"):
        active_risk_policy_source_from_export(document)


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
    evidence = evaluate().model_copy(update={field: True})
    with pytest.raises(VirtualPretradeRiskContractError, match="UNSAFE"):
        assert_pretrade_risk_evidence_safe(evidence)


def test_json_and_markdown_export_are_secret_safe():
    evidence = evaluate()
    payload = export_pretrade_risk_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_pretrade_risk_markdown(evidence)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"'):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert_pretrade_risk_pass(evidence)


def test_assert_pass_raises_on_reject():
    evidence = evaluate(context=passing_context(trading_halt_flag=True))
    with pytest.raises(VirtualPretradeRiskContractError, match="NOT_PASS"):
        assert_pretrade_risk_pass(evidence)
