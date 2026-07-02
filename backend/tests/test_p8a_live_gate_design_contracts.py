from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_contracts import (
    VirtualLiveGateDesignContractError,
    assert_live_gate_design_ready,
    assert_live_gate_design_safe,
    export_live_gate_design_json,
    operator_package_from_export,
    render_live_gate_design_markdown,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    VirtualOperatorPackageContractError,
    assert_operator_package_payload_safe,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import (
    operator_package_document,
    ready_operator_package,
)


def test_operator_package_round_trip_and_secret_safe_exports():
    package = operator_package_from_export(operator_package_document())
    evidence = build_virtual_live_gate_design(package, now=P7I_NOW)
    assert_live_gate_design_ready(evidence)
    payload = export_live_gate_design_json(evidence)
    markdown = render_live_gate_design_markdown(evidence)
    assert payload["kis_virtual_live_gate_design"]["hashkey_allowed"] is False
    assert "Order/hashkey/signing/cash-order/OMS allowed: false" in markdown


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
def test_true_operator_package_permission_or_execution_flag_is_rejected(field):
    package = ready_operator_package().model_copy(update={field: True})
    document = {"kis_virtual_operator_package": package.model_dump(mode="python")}
    with pytest.raises(VirtualLiveGateDesignContractError, match="PACKAGE_UNSAFE"):
        operator_package_from_export(document)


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
def test_true_design_permission_or_execution_flag_is_rejected(field):
    evidence = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    unsafe = evidence.model_copy(update={field: True})
    with pytest.raises(VirtualLiveGateDesignContractError, match="DESIGN_UNSAFE"):
        assert_live_gate_design_safe(unsafe)


@pytest.mark.parametrize(
    "unsafe",
    [
        {"broker_order_id": "x"},
        {"account_no": "x"},
        {"api_token": "x"},
        {"client_secret": "x"},
        {"hashkey": "x"},
        {"tr_id": "x"},
        {"raw_payload": "x"},
    ],
)
def test_secret_order_or_raw_field_is_rejected(unsafe):
    with pytest.raises(VirtualOperatorPackageContractError, match="UNSAFE_PAYLOAD"):
        assert_operator_package_payload_safe(unsafe)
