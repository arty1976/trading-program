from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    VirtualOrderBatchReadiness,
    VirtualOrderBatchStatus,
    virtual_order_batch_fingerprint,
)
from backend.tests.p7d_fixtures import valid_batch


def test_valid_batch_is_blocked_ready_for_simulation():
    batch = valid_batch()
    assert batch.status is VirtualOrderBatchStatus.BLOCKED
    assert batch.readiness is VirtualOrderBatchReadiness.READY_FOR_SIMULATION
    assert batch.submitted is False
    assert batch.downstream_ready is False


def test_batch_fingerprint_and_id_are_deterministic():
    first = valid_batch()
    second = valid_batch()
    assert first.batch_id == second.batch_id
    assert first.output_fingerprint == second.output_fingerprint
    assert virtual_order_batch_fingerprint(first) == first.output_fingerprint


def test_replay_fingerprint_mismatch_rejected():
    payload = valid_batch().model_dump(mode="python")
    payload["impact"]["replay_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError):
        VirtualOrderBatch.model_validate(payload)


@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
def test_execution_flags_cannot_be_true(field):
    payload = valid_batch().model_dump(mode="python")
    payload[field] = True
    with pytest.raises(ValidationError):
        VirtualOrderBatch.model_validate(payload)


@pytest.mark.parametrize(
    "field",
    ["raw_payload", "account_no", "token", "secret", "hashkey", "tr_id", "broker_order_id"],
)
def test_forbidden_fields_rejected(field):
    payload = valid_batch().model_dump(mode="python")
    payload[field] = "unsafe"
    with pytest.raises(ValidationError):
        VirtualOrderBatch.model_validate(payload)
