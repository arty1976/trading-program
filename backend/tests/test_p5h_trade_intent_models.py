from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.trading.trade_intent_models import (
    TRADE_INTENT_SCHEMA_VERSION,
    TradeIntentPolicy,
    TradeIntentSideHint,
    assert_trade_intent_safe,
)


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)


def test_trade_intent_snapshot_schema_from_fixture(build_trade_intent_snapshot):
    snapshot = build_trade_intent_snapshot()
    delta = snapshot.deltas[0]
    assert snapshot.schema_version == TRADE_INTENT_SCHEMA_VERSION
    assert snapshot.manifest.network_calls == 0
    assert delta.side_hint is TradeIntentSideHint.BUY
    assert delta.current_weight == Decimal("0.0000")
    assert delta.target_weight > 0
    assert delta.weight_delta == delta.target_weight
    assert delta.max_notional_hint > 0
    assert delta.cash_impact_hint < 0


def test_trade_intent_models_forbid_executable_fields():
    with pytest.raises(ValueError, match="Executable order field"):
        assert_trade_intent_safe({"quantity": 1})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_trade_intent_safe({"order_price": 70000})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_trade_intent_safe({"broker_order_id": "abc"})
    with pytest.raises(ValueError, match="Executable order field"):
        assert_trade_intent_safe({"account_no": "123"})
    with pytest.raises(ValueError, match="Raw trade-intent field"):
        assert_trade_intent_safe({"raw_kis_response": {"ok": True}})


def test_extra_fields_are_forbidden():
    with pytest.raises(ValueError, match="Extra inputs"):
        TradeIntentPolicy.model_validate(
            {
                "min_delta_weight": "0.0001",
                "allow_network_calls": False,
                "unexpected": "blocked",
            }
        )
