from copy import deepcopy
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.portfolio.fixture_loader import (
    PortfolioStateProviderResult,
    load_portfolio_state_fixture,
)
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision
from backend.trading.trade_intent_builder import (
    TradeIntentBuildError,
    TradeIntentDeltaBuilder,
)
from backend.trading.trade_intent_models import TradeIntentReasonCode, TradeIntentSideHint


FIXTURES = Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
AS_OF = date(2026, 6, 22)
KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
FINGERPRINT = "c" * 64


def _portfolio_payload():
    return deepcopy(load_portfolio_state_fixture(FIXTURES / "portfolio_state_pass.json").payload)


def _state(payload=None):
    payload = payload or _portfolio_payload()
    return PortfolioStateBuilder().build(
        provider_result=PortfolioStateProviderResult(
            payload=payload,
            input_fingerprint=FINGERPRINT,
            network_calls=0,
        ),
        as_of_date=AS_OF,
        now=FIXED_NOW,
    )


def _target_and_bridge():
    target = p5f_target_snapshot()
    bridge_result = validate_ai_decision_against_target(
        valid_bridge_decision(target),
        target,
    )
    return target, bridge_result


def test_builder_creates_buy_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    snapshot = TradeIntentDeltaBuilder().build(
        target_snapshot=target,
        bridge_result=bridge_result,
        portfolio_state=_state(),
        now=FIXED_NOW,
    )
    delta = snapshot.deltas[0]
    assert snapshot.manifest.network_calls == 0
    assert delta.symbol == bridge_result.decision.symbol
    assert delta.side_hint is TradeIntentSideHint.BUY
    assert delta.current_weight == 0
    assert delta.target_weight == bridge_result.decision.target_weight
    assert delta.weight_delta == bridge_result.decision.target_weight
    assert TradeIntentReasonCode.TARGET_DELTA_BUY in delta.reason_codes


def test_pending_order_conflict_blocks_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    payload = _portfolio_payload()
    payload["pending_orders"] = [
        {
            "client_intent_ref": "intent-005930",
            "symbol": bridge_result.decision.symbol,
            "side": "BUY",
            "remaining_shares": 1,
            "target_weight_delta": "0.01",
            "status": "PENDING",
            "created_at": "2026-06-22T16:25:00+09:00",
            "valid_until": "2026-06-22T16:55:00+09:00",
        }
    ]
    with pytest.raises(TradeIntentBuildError, match=TradeIntentReasonCode.PENDING_CONFLICT.value):
        TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=_state(payload),
            now=FIXED_NOW,
        )


def test_cash_shortfall_blocks_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    payload = _portfolio_payload()
    payload["cash"]["available_cash_krw"] = "20000000"
    payload["cash"]["settled_cash_krw"] = "20000000"
    payload["cash"]["total_cash_krw"] = "20000000"
    payload["cash"]["cash_weight"] = "0.20"
    with pytest.raises(TradeIntentBuildError, match=TradeIntentReasonCode.CASH_INSUFFICIENT.value):
        TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=_state(payload),
            now=FIXED_NOW,
        )


def test_exposure_breach_blocks_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    payload = _portfolio_payload()
    payload["exposures"]["sector_weights"]["KOSPI"] = "0.20"
    with pytest.raises(TradeIntentBuildError, match=TradeIntentReasonCode.EXPOSURE_LIMIT_EXCEEDED.value):
        TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=_state(payload),
            now=FIXED_NOW,
        )


def test_lineage_mismatch_blocks_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    bad_lineage = bridge_result.decision.lineage.model_copy(
        update={"target_output_fingerprint": "f" * 64}
    )
    bad_decision = bridge_result.decision.model_copy(update={"lineage": bad_lineage})
    bad_bridge = bridge_result.model_copy(update={"decision": bad_decision})
    with pytest.raises(TradeIntentBuildError, match=TradeIntentReasonCode.LINEAGE_MISMATCH.value):
        TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bad_bridge,
            portfolio_state=_state(),
            now=FIXED_NOW,
        )


def test_network_calls_block_trade_intent_delta():
    target, bridge_result = _target_and_bridge()
    bad_bridge = bridge_result.model_copy(update={"network_calls": 1})
    with pytest.raises(
        TradeIntentBuildError,
        match=TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value,
    ):
        TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bad_bridge,
            portfolio_state=_state(),
            now=FIXED_NOW,
        )
