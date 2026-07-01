from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
    kis_virtual_batch_execution_fingerprint,
)
from backend.tests.p7f_fixtures import plan


def test_plan_fingerprint_and_id_self_consistent():
    item = plan()
    assert item.execution_plan_id == "VXP-" + item.output_fingerprint[:24]
    assert kis_virtual_batch_execution_fingerprint(item) == item.output_fingerprint
    assert item.schema_version == "p7f.v1"
    assert item.submitted is False
    assert item.item_count == len(item.ordered_items)


def test_plan_rejects_tamper():
    payload = plan().model_dump(mode="python")
    payload["item_count"] = 99
    with pytest.raises(ValidationError):
        KisVirtualBatchExecutionPlan.model_validate(payload)


def test_plan_rejects_unordered_items():
    payload = plan().model_dump(mode="python")
    payload["ordered_items"] = list(reversed(payload["ordered_items"]))
    with pytest.raises(ValidationError):
        KisVirtualBatchExecutionPlan.model_validate(payload)


def test_plan_rejects_replay_mismatch():
    payload = plan().model_dump(mode="python")
    payload["replay_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError):
        KisVirtualBatchExecutionPlan.model_validate(payload)


def test_plan_blocks_forbidden_fields():
    for field in ("broker_order_id", "account_no", "token", "hashkey", "tr_id"):
        payload = plan().model_dump(mode="python")
        payload[field] = "X"
        with pytest.raises(ValidationError):
            KisVirtualBatchExecutionPlan.model_validate(payload)


def test_plan_safety_flags_false():
    item = plan()
    assert item.submitted is False
    assert item.order_endpoint_called is False
    assert item.signing_endpoint_called is False
    assert item.cash_order_endpoint_called is False
    assert item.oms_submit_attempted is False
    assert item.live_auto_enabled is False
    assert item.kis_real_order_enabled is False
