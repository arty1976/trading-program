from __future__ import annotations

import json

import pytest

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_execution_export import (
    KisVirtualExecutionExportError,
    assert_execution_safe,
    export_execution_json,
    render_execution_markdown,
)
from backend.portfolio.kis_virtual_execution_models import KisVirtualExecutionResult
from backend.tests.p6k_fixtures import pass_result


_FORBIDDEN = ("account_no", "token", "app_secret", "hashkey", "tr_id", "broker_order_id")


def test_export_json_is_secret_safe():
    bundle = export_execution_json(pass_result())
    assert bundle["schema_version"] == "p6k.v1"
    assert_portfolio_state_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


def test_markdown_is_secret_safe():
    markdown = render_execution_markdown(pass_result())
    assert "# KIS Virtual One-Time Read-Only Execution" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered


@pytest.mark.parametrize(
    "field",
    [
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
    ],
)
def test_flag_true_fails_contract(field):
    payload = pass_result().model_dump(mode="python")
    tampered = KisVirtualExecutionResult.model_construct(**{**payload, field: True})
    with pytest.raises(KisVirtualExecutionExportError):
        assert_execution_safe(tampered)
