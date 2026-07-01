from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
    kis_virtual_order_simulation_fingerprint,
)
from backend.tests.p7b_fixtures import result


def test_fingerprint_and_id_self_consistent():
    item = result()
    assert item.simulation_id == "VOS-" + item.output_fingerprint[:24]
    assert kis_virtual_order_simulation_fingerprint(item) == item.output_fingerprint
    assert item.schema_version == "p7b.v1"
    assert item.submitted is False


def test_rejects_tamper():
    payload = result().model_dump(mode="python")
    payload["filled_quantity"] = 99
    with pytest.raises(ValidationError):
        KisVirtualOrderSimulationResult.model_validate(payload)


def test_replay_mismatch_rejected():
    payload = result().model_dump(mode="python")
    payload["replay_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError):
        KisVirtualOrderSimulationResult.model_validate(payload)


def test_blocks_forbidden_fields():
    for field in ("broker_order_id", "account_no", "token", "hashkey", "tr_id"):
        payload = result().model_dump(mode="python")
        payload[field] = "X"
        with pytest.raises(ValidationError):
            KisVirtualOrderSimulationResult.model_validate(payload)


def test_allows_quantity_and_price_fields():
    item = result()
    # legitimate order fields survive the paper-ledger safety scanner
    assert item.requested_quantity == 2
    assert item.fills[0].execution_price_krw > 0


def test_safety_flags_false():
    item = result()
    assert item.submitted is False
    assert item.order_endpoint_called is False
    assert item.signing_endpoint_called is False
    assert item.cash_order_endpoint_called is False
    assert item.oms_submit_attempted is False
    assert item.live_auto_enabled is False
    assert item.kis_real_order_enabled is False
