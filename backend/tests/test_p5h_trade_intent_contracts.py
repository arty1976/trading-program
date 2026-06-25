from backend.trading.trade_intent_contracts import (
    TradeIntentUnusableError,
    assert_trade_intent_matches_inputs,
    assert_trade_intent_ready_for_candidate_order_builder,
)
from backend.trading.trade_intent_models import TradeIntentReasonCode


def test_trade_intent_snapshot_is_ready_for_candidate_order_contract(
    build_trade_intent_context,
):
    target, bridge_result, state, snapshot = build_trade_intent_context()
    assert_trade_intent_ready_for_candidate_order_builder(snapshot)
    assert_trade_intent_matches_inputs(
        snapshot=snapshot,
        target_snapshot=target,
        bridge_result=bridge_result,
        portfolio_state=state,
    )


def test_trade_intent_network_calls_block_candidate_order_contract(
    build_trade_intent_snapshot,
):
    snapshot = build_trade_intent_snapshot()
    bad_manifest = snapshot.manifest.model_copy(update={"network_calls": 1})
    bad_snapshot = snapshot.model_copy(update={"manifest": bad_manifest})
    try:
        assert_trade_intent_ready_for_candidate_order_builder(bad_snapshot)
    except TradeIntentUnusableError as exc:
        assert TradeIntentReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value in str(exc)
    else:
        raise AssertionError("Expected trade-intent contract to fail closed")


def test_trade_intent_lineage_mismatch_blocks_input_contract(
    build_trade_intent_context,
):
    target, bridge_result, state, snapshot = build_trade_intent_context()
    bad_lineage = snapshot.lineage.model_copy(
        update={"target_output_fingerprint": "e" * 64}
    )
    bad_snapshot = snapshot.model_copy(update={"lineage": bad_lineage})
    try:
        assert_trade_intent_matches_inputs(
            snapshot=bad_snapshot,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
        )
    except TradeIntentUnusableError as exc:
        assert TradeIntentReasonCode.LINEAGE_MISMATCH.value in str(exc)
    else:
        raise AssertionError("Expected trade-intent lineage mismatch to fail closed")
