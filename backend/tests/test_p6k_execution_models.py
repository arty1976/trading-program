from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_execution_models import (
    KisVirtualExecutionResult,
    kis_virtual_execution_fingerprint,
)
from backend.tests.p6k_fixtures import pass_result


def test_pass_fingerprint_and_id_self_consistent():
    result = pass_result()
    assert result.execution_id == "KVX-" + result.output_fingerprint[:24]
    assert kis_virtual_execution_fingerprint(result) == result.output_fingerprint
    assert result.schema_version == "p6k.v1"
    assert result.status.value == "PASS"
    assert result.contacted_kis is True
    assert result.p6j_attempt_id is not None
    assert result.p6i_record_id is not None


def test_rejects_tamper():
    payload = pass_result().model_dump(mode="python")
    payload["position_count"] = 123
    with pytest.raises(ValidationError):
        KisVirtualExecutionResult.model_validate(payload)


def test_unconfirmed_contact_rejected():
    payload = pass_result().model_dump(mode="python")
    payload["confirmed"] = False
    with pytest.raises(ValidationError):
        KisVirtualExecutionResult.model_validate(payload)


def test_blocked_cannot_carry_p6i_record():
    # construct a blocked-looking payload that also claims a P6I record id
    payload = pass_result().model_dump(mode="python")
    payload.update(
        status="BLOCKED",
        outcome_reason="NOT_CONFIRMED",
        contacted_kis=False,
        network_calls=0,
        position_count=0,
        open_order_count=0,
        p6j_attempt_id=None,
    )
    with pytest.raises(ValidationError):
        KisVirtualExecutionResult.model_validate(payload)


def test_blocks_forbidden_fields():
    for field in ("account_no", "token", "app_secret", "hashkey", "tr_id", "broker_order_id"):
        payload = pass_result().model_dump(mode="python")
        payload[field] = "X"
        with pytest.raises(ValidationError):
            KisVirtualExecutionResult.model_validate(payload)


def test_safety_flags_false():
    result = pass_result()
    assert result.order_endpoint_called is False
    assert result.signing_endpoint_called is False
    assert result.cash_order_endpoint_called is False
    assert result.oms_submit_attempted is False
    assert result.live_auto_enabled is False
    assert result.kis_real_order_enabled is False
