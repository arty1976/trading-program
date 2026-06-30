from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    VirtualOrderIntent,
    VirtualOrderSide,
    assert_virtual_order_safe,
    virtual_order_decision_fingerprint,
)
from backend.tests.p7a_fixtures import decision, intent


def test_intent_allows_quantity_and_price():
    item = intent(quantity=3, price="50000")
    assert item.quantity == 3
    assert item.intended_notional_krw == Decimal("150000")


def test_intent_rejects_notional_mismatch():
    with pytest.raises(ValidationError):
        VirtualOrderIntent(
            client_intent_ref="r",
            symbol="005930",
            side=VirtualOrderSide.BUY,
            quantity=2,
            limit_price_krw=Decimal("1000"),
            intended_notional_krw=Decimal("9999"),
        )


def test_decision_fingerprint_and_id_self_consistent():
    item = decision()
    assert item.decision_id == "VOB-" + item.output_fingerprint[:24]
    assert virtual_order_decision_fingerprint(item) == item.output_fingerprint
    assert item.schema_version == "p7a.v1"
    assert item.submitted is False


def test_decision_rejects_tamper():
    payload = decision().model_dump(mode="python")
    payload["quantity"] = 999
    with pytest.raises(ValidationError):
        VirtualOrderBoundaryDecision.model_validate(payload)


def test_order_safe_blocks_broker_and_secret_fields_but_allows_price():
    # legitimate order fields are allowed
    assert_virtual_order_safe({"quantity": 10, "limit_price_krw": "1000"})
    for forbidden in (
        {"broker_order_id": "ODNO1"},
        {"hashkey": "h"},
        {"tr_id": "VTTC0011U"},
        {"account_no": "123"},
        {"token": "t"},
        {"app_secret": "s"},
        {"raw_kis_response": {"x": 1}},
    ):
        with pytest.raises(ValueError):
            assert_virtual_order_safe(forbidden)


def test_decision_blocks_forbidden_fields():
    for field in ("broker_order_id", "hashkey", "tr_id", "account_no", "token"):
        payload = decision().model_dump(mode="python")
        payload[field] = "X"
        with pytest.raises(ValidationError):
            VirtualOrderBoundaryDecision.model_validate(payload)
