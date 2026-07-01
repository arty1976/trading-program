from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_batch_execution_contracts import (
    VirtualOrderBatchExecutionContractError,
    assert_execution_plan_safe,
    export_execution_plan_json,
    render_execution_plan_markdown,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)
from backend.tests.p7f_fixtures import plan


_FORBIDDEN = ("broker_order_id", "account_no", "token", "hashkey", "tr_id", "app_secret")


def test_safe_plan_passes_contract():
    assert_execution_plan_safe(plan())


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
    payload = plan().model_dump(mode="python")
    tampered = KisVirtualBatchExecutionPlan.model_construct(**{**payload, field: True})
    with pytest.raises(VirtualOrderBatchExecutionContractError):
        assert_execution_plan_safe(tampered)


def test_export_json_is_secret_safe():
    bundle = export_execution_plan_json(plan())
    assert bundle["schema_version"] == "p7f.v1"
    assert_virtual_order_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


def test_markdown_is_secret_safe():
    markdown = render_execution_plan_markdown(plan())
    assert "# KIS Virtual Batch Execution Plan" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered
