from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_actual_smoke_models import (
    KisVirtualActualSmokeResult,
    kis_virtual_actual_smoke_fingerprint,
)
from backend.tests.p6j_fixtures import pass_result


def test_pass_result_fingerprint_and_id_self_consistent():
    result = pass_result()
    assert result.attempt_id == "KVA-" + result.output_fingerprint[:24]
    assert kis_virtual_actual_smoke_fingerprint(result) == result.output_fingerprint
    assert result.schema_version == "p6j.v1"
    assert result.status.value == "PASS"
    assert result.contacted_kis is True
    assert result.network_calls == 2


def test_result_rejects_tamper():
    payload = pass_result().model_dump(mode="python")
    payload["position_count"] = 999
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)


def test_result_requires_timezone_aware_checked_at():
    payload = pass_result().model_dump(mode="python")
    payload["checked_at"] = payload["checked_at"].replace(tzinfo=None)
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)


def test_unconfirmed_contact_is_rejected():
    payload = pass_result().model_dump(mode="python")
    payload["confirmed"] = False
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)


def test_pass_requires_non_empty_counts():
    payload = pass_result().model_dump(mode="python")
    payload["position_count"] = 0
    payload["open_order_count"] = 0
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)


def test_result_blocks_forbidden_fields():
    payload = pass_result().model_dump(mode="python")
    payload["account_no"] = "123-45"
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)
    payload = pass_result().model_dump(mode="python")
    payload["broker_order_id"] = "ODNO-1"
    with pytest.raises(ValidationError):
        KisVirtualActualSmokeResult.model_validate(payload)


def test_safety_flags_are_false():
    result = pass_result()
    assert result.order_endpoint_called is False
    assert result.signing_endpoint_called is False
    assert result.cash_order_endpoint_called is False
    assert result.oms_submit_attempted is False
    assert result.live_auto_enabled is False
    assert result.kis_real_order_enabled is False
