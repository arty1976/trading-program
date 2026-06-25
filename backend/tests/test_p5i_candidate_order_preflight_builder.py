from datetime import date

import pytest

from backend.config import Settings
from backend.orders.candidate_builder import CandidateOrderBuilder
from backend.orders.order_intent import CandidateOrderResult, OrderIntent
from backend.risk.guard import RiskGuard
from backend.risk.risk_policy import RiskPolicy
from backend.trading.candidate_order_preflight import (
    CandidateOrderPreflightError,
    CandidateOrderRiskPreflightBuilder,
)
from backend.trading.candidate_order_preflight_models import (
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightStatus,
)


def _settings(**overrides):
    defaults = {
        "_env_file": None,
        "MAX_SINGLE_ORDER_VALUE_KRW": 2_000_000.0,
        "MAX_LIQUIDITY_PARTICIPATION_RATE": 0.005,
        "MAX_POSITION_WEIGHT": 0.10,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_builder_runs_candidate_builder_and_risk_guard_pass(
    build_candidate_order_preflight_context,
):
    *_, snapshot = build_candidate_order_preflight_context()
    evidence = snapshot.evidence[0]
    assert snapshot.status is CandidateOrderPreflightStatus.PASS
    assert evidence.risk_guard_status == "PASS"
    assert CandidateOrderPreflightReasonCode.PREFLIGHT_PASS in evidence.reason_codes
    assert CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN in evidence.reason_codes


def test_trade_intent_lineage_mismatch_blocks_preflight(
    build_trade_intent_context,
    p5i_market_input,
):
    target, bridge_result, state, trade_intent = build_trade_intent_context()
    bad_lineage = trade_intent.lineage.model_copy(
        update={"target_output_fingerprint": "d" * 64}
    )
    bad_trade_intent = trade_intent.model_copy(update={"lineage": bad_lineage})
    with pytest.raises(
        CandidateOrderPreflightError,
        match=CandidateOrderPreflightReasonCode.LINEAGE_MISMATCH.value,
    ):
        CandidateOrderRiskPreflightBuilder().build(
            trade_intent=bad_trade_intent,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            market_input=p5i_market_input(),
        )


def test_candidate_builder_blocked_returns_fail_snapshot(
    build_candidate_order_preflight_context,
):
    builder = CandidateOrderRiskPreflightBuilder(
        candidate_builder=CandidateOrderBuilder(settings=_settings(MAX_SINGLE_ORDER_VALUE_KRW=10_000))
    )
    *_, snapshot = build_candidate_order_preflight_context(builder=builder)
    assert snapshot.status is CandidateOrderPreflightStatus.FAIL
    assert CandidateOrderPreflightReasonCode.CANDIDATE_BUILD_BLOCKED in snapshot.evidence[0].reason_codes
    assert snapshot.evidence[0].next_stage_allowed is False


def test_risk_guard_fail_blocks_preflight(
    build_candidate_order_preflight_context,
):
    builder = CandidateOrderRiskPreflightBuilder(
        risk_guard=RiskGuard(policy=RiskPolicy(max_single_order_value=100_000))
    )
    *_, snapshot = build_candidate_order_preflight_context(builder=builder)
    assert snapshot.status is CandidateOrderPreflightStatus.FAIL
    assert snapshot.evidence[0].risk_guard_status == "FAIL"
    assert CandidateOrderPreflightReasonCode.RISK_GUARD_FAIL in snapshot.evidence[0].reason_codes
    assert snapshot.evidence[0].next_stage_allowed is False


def test_risk_guard_warn_is_allowed_outside_live_auto(
    build_candidate_order_preflight_context,
    p5i_market_input,
):
    *_, snapshot = build_candidate_order_preflight_context(
        market_input=p5i_market_input(bid_ask_spread_pct="0.019"),
    )
    assert snapshot.status is CandidateOrderPreflightStatus.WARN
    assert snapshot.evidence[0].risk_guard_status == "WARN"
    assert CandidateOrderPreflightReasonCode.RISK_GUARD_WARN_REVIEW_REQUIRED in snapshot.evidence[0].reason_codes
    assert snapshot.evidence[0].next_stage_allowed is True


class _FakeCandidateBuilder:
    def build(self, context, decision):
        return CandidateOrderResult(
            status="PASS",
            order_intent=OrderIntent(
                symbol=decision.symbol,
                side="BUY",
                decision="BUY",
                quantity=1,
                price=71000,
                notional_value=71000,
                order_value=71000,
                target_weight=decision.target_weight,
                max_order_value=decision.max_order_value,
                order_reason="fake internal candidate for live_auto warn policy",
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            ),
        )


def test_risk_guard_warn_blocks_live_auto(
    build_candidate_order_preflight_context,
    p5i_market_input,
):
    builder = CandidateOrderRiskPreflightBuilder(
        candidate_builder=_FakeCandidateBuilder()
    )
    *_, snapshot = build_candidate_order_preflight_context(
        builder=builder,
        market_input=p5i_market_input(bid_ask_spread_pct="0.019"),
        trading_mode="live_auto",
    )
    assert snapshot.status is CandidateOrderPreflightStatus.FAIL
    assert snapshot.evidence[0].risk_guard_status == "WARN"
    assert CandidateOrderPreflightReasonCode.RISK_GUARD_WARN_LIVE_AUTO_BLOCKED in snapshot.evidence[0].reason_codes
    assert snapshot.evidence[0].next_stage_allowed is False


def test_network_calls_block_preflight(
    build_trade_intent_context,
    p5i_market_input,
):
    target, bridge_result, state, trade_intent = build_trade_intent_context()
    bad_manifest = trade_intent.manifest.model_copy(update={"network_calls": 1})
    bad_trade_intent = trade_intent.model_copy(update={"manifest": bad_manifest})
    with pytest.raises(
        CandidateOrderPreflightError,
        match=CandidateOrderPreflightReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value,
    ):
        CandidateOrderRiskPreflightBuilder().build(
            trade_intent=bad_trade_intent,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            market_input=p5i_market_input(),
        )
