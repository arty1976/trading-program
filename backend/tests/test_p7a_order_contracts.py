from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_order_contracts import (
    VirtualOrderContractError,
    assert_virtual_order_decision_safe,
    export_virtual_order_json,
    render_virtual_order_markdown,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    assert_virtual_order_safe,
)
from backend.tests.p7a_fixtures import decision


_FORBIDDEN = ("broker_order_id", "hashkey", "tr_id", "account_no", "token", "app_secret")


def test_safe_decision_passes_contract():
    assert_virtual_order_decision_safe(decision())


@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
    ],
)
def test_flag_true_fails_contract(field):
    payload = decision().model_dump(mode="python")
    tampered = VirtualOrderBoundaryDecision.model_construct(**{**payload, field: True})
    with pytest.raises(VirtualOrderContractError):
        assert_virtual_order_decision_safe(tampered)


def test_export_json_is_secret_safe():
    bundle = export_virtual_order_json(decision())
    assert bundle["schema_version"] == "p7a.v1"
    assert_virtual_order_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


def test_markdown_is_secret_safe():
    markdown = render_virtual_order_markdown(decision())
    assert "# KIS Virtual Order Boundary Decision" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered
