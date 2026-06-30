from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from backend.portfolio.kis_virtual_state_adapter import (
    KisVirtualPortfolioStateAdapter,
    KisVirtualStateAdapterError,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlyReasonCode
from backend.portfolio.models import PortfolioStateStatus
from backend.tests.p6h_fixtures import AS_OF, KST, NOW, kis_readout


def _adapt(readout):
    return KisVirtualPortfolioStateAdapter().to_portfolio_state(
        readout, as_of_date=AS_OF, now=NOW
    )


def test_adapter_builds_pass_portfolio_state():
    snapshot = _adapt(kis_readout())
    assert snapshot.status is PortfolioStateStatus.PASS
    assert snapshot.snapshot_id.startswith("PST-")
    assert len(snapshot.positions) == 1
    position = snapshot.positions[0]
    assert position.symbol == "005930"
    assert position.current_weight == round(position.current_weight, 8)
    assert snapshot.cash.total_equity_krw > 0


def test_adapter_is_deterministic():
    first = _adapt(kis_readout())
    second = _adapt(kis_readout())
    assert first.output_fingerprint == second.output_fingerprint
    assert first.snapshot_id == second.snapshot_id


def _reason(readout):
    with pytest.raises(KisVirtualStateAdapterError) as exc:
        _adapt(readout)
    return exc.value.reason


def test_adapter_blocks_raw_broker_payload():
    assert _reason(kis_readout(raw_kis_response={"x": 1})) is (
        KisVirtualReadonlyReasonCode.RAW_BROKER_PAYLOAD
    )


@pytest.mark.parametrize("field", ["account_no", "token", "hashkey", "tr_id"])
def test_adapter_blocks_sensitive_fields(field):
    assert _reason(kis_readout(**{field: "X"})) is (
        KisVirtualReadonlyReasonCode.SENSITIVE_FIELD_PRESENT
    )


def test_adapter_blocks_non_virtual_environment():
    assert _reason(kis_readout(environment="real")) is (
        KisVirtualReadonlyReasonCode.ENVIRONMENT_NOT_VIRTUAL
    )


def test_adapter_blocks_missing_cash():
    payload = kis_readout()
    payload.pop("cash")
    assert _reason(payload) is KisVirtualReadonlyReasonCode.MISSING_CASH


def test_adapter_blocks_schema_mismatch():
    assert _reason(kis_readout(positions=[{"symbol": "12345", "name": "x", "held_shares": 1, "market_value_krw": "1"}])) is (
        KisVirtualReadonlyReasonCode.SCHEMA_MISMATCH
    )


def test_adapter_blocks_stale_data():
    stale = kis_readout(observed_at=(NOW - timedelta(hours=5)).isoformat())
    assert _reason(stale) is KisVirtualReadonlyReasonCode.STALE_DATA


def test_adapter_blocks_invalid_position_weight():
    heavy = kis_readout(
        positions=[
            {
                "symbol": "005930",
                "name": "Samsung",
                "held_shares": 100,
                "market_value_krw": "20000000",  # 0.20 > max_position_weight 0.15
                "sector": "TECH",
                "theme": "AI",
            }
        ]
    )
    assert _reason(heavy) is KisVirtualReadonlyReasonCode.INVALID_POSITION


def test_adapter_blocks_pending_order_mismatch():
    pending = [
        {
            "client_intent_ref": f"ref-{i}",
            "symbol": "005930",
            "side": "BUY",
            "remaining_shares": 1,
            "status": "PENDING",
            "created_at": NOW.isoformat(),
        }
        for i in range(2)
    ]
    assert _reason(kis_readout(pending_orders=pending)) is (
        KisVirtualReadonlyReasonCode.PENDING_ORDER_MISMATCH
    )


def test_adapter_blocks_network_calls():
    assert _reason(kis_readout(network_calls=1)) is (
        KisVirtualReadonlyReasonCode.NETWORK_FORBIDDEN
    )
