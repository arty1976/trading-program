from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_operator_package_builder import (
    build_virtual_operator_package,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    VirtualOperatorPackageContractError,
    assert_operator_package_payload_safe,
    assert_operator_package_ready,
    assert_operator_package_safe,
    assert_operator_package_source_safe,
    export_operator_package_json,
    render_operator_package_markdown,
    source_from_p7j_export,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7k_fixtures import approved_source, p7j_export_document


def test_p7j_export_round_trip_and_secret_safe_exports():
    source = source_from_p7j_export(p7j_export_document(approved_source()))
    package = build_virtual_operator_package(source, now=P7I_NOW)
    assert_operator_package_ready(package)
    payload = export_operator_package_json(package)
    markdown = render_operator_package_markdown(package)
    assert payload["kis_virtual_operator_package"]["hashkey_allowed"] is False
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
def test_true_permission_or_execution_flag_is_rejected(field):
    package = build_virtual_operator_package(approved_source(), now=P7I_NOW)
    unsafe = package.model_copy(update={field: True})
    with pytest.raises(VirtualOperatorPackageContractError, match="PACKAGE_UNSAFE"):
        assert_operator_package_safe(unsafe)


@pytest.mark.parametrize(
    "unsafe",
    [
        {"raw_payload": "x"},
        {"account_no": "123"},
        {"api_token": "x"},
        {"client_secret": "x"},
        {"hashkey": "x"},
        {"tr_id": "x"},
        {"broker_order_id": "x"},
    ],
)
def test_unsafe_secret_broker_or_raw_field_is_rejected(unsafe):
    with pytest.raises(VirtualOperatorPackageContractError, match="UNSAFE_PAYLOAD"):
        assert_operator_package_payload_safe(unsafe)


def test_tampered_p7j_execution_flag_is_rejected():
    source = approved_source()
    unsafe_evidence = source.evidence.model_copy(update={"submitted": True})
    unsafe_source = source.model_copy(update={"evidence": unsafe_evidence})
    with pytest.raises(VirtualOperatorPackageContractError, match="SOURCE_UNSAFE"):
        assert_operator_package_source_safe(unsafe_source)
