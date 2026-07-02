from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_exit_policy_contracts import (
    VirtualExitPolicyContractError,
    assert_exit_evaluation_actionable,
    assert_exit_evaluation_safe,
    assert_exit_policy_build_safe,
    exit_parent_policy_source_from_export,
    export_exit_evaluation_json,
    render_exit_evaluation_markdown,
)
from backend.tests.p8g_fixtures import (
    active_parent_export,
    built_policy,
    evaluate,
    evaluation_context,
)


def test_active_parent_export_round_trip():
    source = exit_parent_policy_source_from_export(active_parent_export())
    assert source.lifecycle_status.value == "ACTIVE_READY_CANDIDATE"


@pytest.mark.parametrize("status", ["REVOKED", "SUPERSEDED", "NOT_READY", "FAIL"])
def test_non_active_parent_export_is_blocked(status):
    with pytest.raises(VirtualExitPolicyContractError, match="UNSAFE"):
        exit_parent_policy_source_from_export(
            active_parent_export(policy_status=status)
        )


def test_policy_build_contract_revalidates_field_audit():
    assert_exit_policy_build_safe(built_policy())
    tampered = built_policy().model_copy(update={"missing_fields": ["STOP_LOSS_PCT"]})
    with pytest.raises(VirtualExitPolicyContractError, match="UNSAFE|MISMATCH"):
        assert_exit_policy_build_safe(tampered)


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
    with pytest.raises(VirtualExitPolicyContractError, match="UNSAFE"):
        assert_exit_evaluation_safe(evidence)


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
def test_parent_export_rejects_unsafe_fields(unsafe):
    document = active_parent_export()
    document.update(unsafe)
    with pytest.raises(VirtualExitPolicyContractError, match="UNSAFE"):
        exit_parent_policy_source_from_export(document)


def test_json_and_markdown_exports_are_secret_safe():
    evidence = evaluate(context=evaluation_context(kill_switch_active=True))
    payload = export_exit_evaluation_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_exit_evaluation_markdown(evidence)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"'):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert "grants order permission: false" in markdown.lower()
    assert_exit_evaluation_actionable(evidence)
