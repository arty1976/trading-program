from __future__ import annotations

from backend.portfolio.kis_virtual_order_batch_builder import VirtualOrderBatchBuilder
from backend.portfolio.kis_virtual_order_models import VirtualOrderSide
from backend.tests.p7a_fixtures import NOW, intent, pending_snapshot, snapshot
from backend.tests.p7d_fixtures import low_cash_snapshot, policy, valid_batch, valid_intents


def _build(intents, state=None, **policy_overrides):
    return VirtualOrderBatchBuilder().build_from_intents(
        intents,
        state or snapshot(),
        policy=policy(**policy_overrides),
        now=NOW,
    )


def test_cost_slippage_cash_and_position_impact_calculated():
    batch = valid_batch()
    assert batch.impact.batch_notional_krw == 1500000
    assert batch.impact.estimated_commission_krw > 0
    assert batch.impact.estimated_slippage_krw > 0
    assert batch.impact.net_cash_impact_krw < 0
    assert batch.impact.position_deltas == {"000660": 1, "005930": 1}


def test_insufficient_cash_is_batch_level_failure():
    batch = _build(valid_intents(), low_cash_snapshot())
    assert all(item.boundary_decision.status.value == "BLOCKED" for item in batch.items)
    assert "INSUFFICIENT_BATCH_CASH" in batch.reason_codes


def test_aggregate_sell_quantity_exceeds_holdings():
    batch = _build(
        [
            intent(ref="sell-1", side=VirtualOrderSide.SELL, quantity=60, price="100000"),
            intent(ref="sell-2", side=VirtualOrderSide.SELL, quantity=60, price="100000"),
        ]
    )
    assert "AGGREGATE_SELL_EXCEEDS_HOLDINGS" in batch.reason_codes


def test_pending_order_conflict_rejected():
    batch = _build([intent()], pending_snapshot())
    assert "PENDING_ORDER_CONFLICT" in batch.reason_codes


def test_max_batch_notional_rejected():
    batch = _build(valid_intents(), max_batch_notional_krw="1000000")
    assert "MAX_BATCH_NOTIONAL_EXCEEDED" in batch.reason_codes


def test_max_turnover_rejected():
    batch = _build(valid_intents(), max_turnover_rate="0.01")
    assert "MAX_TURNOVER_EXCEEDED" in batch.reason_codes


def test_sector_and_theme_exposure_limits_rejected():
    batch = _build(
        valid_intents(), max_sector_weight="0.125", max_theme_weight="0.125"
    )
    assert "SECTOR_EXPOSURE_EXCEEDED" in batch.reason_codes
    assert "THEME_EXPOSURE_EXCEEDED" in batch.reason_codes


def test_missing_new_symbol_classification_is_fail_closed():
    batch = VirtualOrderBatchBuilder().build_from_intents(
        [intent(ref="new", symbol="035420", price="100000")],
        snapshot(),
        now=NOW,
    )
    assert "EXPOSURE_CLASSIFICATION_MISSING" in batch.reason_codes
