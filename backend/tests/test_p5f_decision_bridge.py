from decimal import Decimal

import pytest

from backend.ai.decision_bridge import (
    AIDecisionBridgeError,
    build_ai_decision_input_packet,
    validate_ai_decision_against_target,
)
from backend.ai.decision_bridge_models import (
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeStatus,
)
from backend.data.factor_models import MarketRegime
from backend.strategy.target_weight_models import PortfolioTargetStatus
from backend.tests.p5f_fixtures import FIXED_NOW, p5f_target_snapshot, valid_bridge_decision


def test_pass_target_snapshot_builds_safe_input_packet():
    snapshot = p5f_target_snapshot()
    packet = build_ai_decision_input_packet(snapshot, now=FIXED_NOW)
    assert packet.network_calls == 0
    assert packet.strategy_id == snapshot.strategy_id
    assert packet.market_regime is MarketRegime.RISK_ON
    assert packet.allowed_symbols == ["005930"]
    assert packet.decision_items[0].maximum_target_weight == Decimal("0.1500")
    assert packet.output_contract["executable_trade_fields_allowed"] is False


def test_fail_target_snapshot_blocks_input_packet():
    snapshot = p5f_target_snapshot().model_copy(
        update={
            "status": PortfolioTargetStatus.FAIL,
            "errors": ["forced fail"],
        }
    )
    with pytest.raises(AIDecisionBridgeError, match="TARGET_SNAPSHOT_NOT_PASS"):
        build_ai_decision_input_packet(snapshot, now=FIXED_NOW)


def test_crisis_regime_blocks_input_packet():
    snapshot = p5f_target_snapshot().model_copy(
        update={"market_regime": MarketRegime.CRISIS}
    )
    with pytest.raises(AIDecisionBridgeError, match="MARKET_REGIME_CRISIS"):
        build_ai_decision_input_packet(snapshot, now=FIXED_NOW)


def test_snapshot_network_calls_block_bridge_execution():
    snapshot = p5f_target_snapshot()
    manifest = snapshot.manifest.model_copy(update={"network_calls": 1})
    snapshot = snapshot.model_copy(update={"manifest": manifest})
    result = validate_ai_decision_against_target(valid_bridge_decision(snapshot), snapshot)
    assert result.status is AIDecisionBridgeStatus.FAIL
    assert result.reason_codes == [
        AIDecisionBridgeReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO
    ]


def test_symbol_strategy_weight_reason_and_lineage_alignment_fail_closed():
    snapshot = p5f_target_snapshot()

    wrong_symbol = valid_bridge_decision(snapshot)
    wrong_symbol["symbol"] = "000001"
    assert validate_ai_decision_against_target(
        wrong_symbol, snapshot
    ).reason_codes == [AIDecisionBridgeReasonCode.SYMBOL_NOT_ALLOWED]

    wrong_strategy = valid_bridge_decision(snapshot)
    wrong_strategy["strategy_id"] = "other"
    assert validate_ai_decision_against_target(
        wrong_strategy, snapshot
    ).reason_codes == [AIDecisionBridgeReasonCode.STRATEGY_MISMATCH]

    too_large = valid_bridge_decision(snapshot)
    too_large["target_weight"] = "0.1501"
    assert validate_ai_decision_against_target(
        too_large, snapshot
    ).reason_codes == [AIDecisionBridgeReasonCode.TARGET_WEIGHT_EXCEEDS_BOUND]

    bad_reason = valid_bridge_decision(snapshot)
    bad_reason["reason_codes"] = ["STOP_LOSS_TRIGGERED"]
    assert validate_ai_decision_against_target(
        bad_reason, snapshot
    ).reason_codes == [AIDecisionBridgeReasonCode.REASON_CODE_NOT_ALLOWED]

    bad_lineage = valid_bridge_decision(snapshot)
    bad_lineage["lineage"]["target_output_fingerprint"] = "0" * 64
    assert validate_ai_decision_against_target(
        bad_lineage, snapshot
    ).reason_codes == [AIDecisionBridgeReasonCode.LINEAGE_MISMATCH]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("quantity", 10, AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("order_qty", 10, AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("order_price", 70000, AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("limit_price", 70000, AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("market_order", True, AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("broker_order_id", "abc", AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("account_no", "123", AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("hashkey", "hash", AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("tr_id", "TTTC0802U", AIDecisionBridgeReasonCode.EXECUTABLE_FIELD_FORBIDDEN),
        ("raw_response", {"content": "{}"}, AIDecisionBridgeReasonCode.RAW_RESPONSE_FORBIDDEN),
        ("api_key", "sk-test", AIDecisionBridgeReasonCode.SECRET_FIELD_FORBIDDEN),
    ],
)
def test_forbidden_ai_output_fields_are_blocked(field, value, reason):
    snapshot = p5f_target_snapshot()
    payload = valid_bridge_decision(snapshot)
    payload[field] = value
    result = validate_ai_decision_against_target(payload, snapshot)
    assert result.status is AIDecisionBridgeStatus.FAIL
    assert result.reason_codes == [reason]


def test_valid_mock_ai_decision_passes_bridge_contract():
    snapshot = p5f_target_snapshot()
    result = validate_ai_decision_against_target(valid_bridge_decision(snapshot), snapshot)
    assert result.status is AIDecisionBridgeStatus.PASS
    assert result.network_calls == 0
    assert result.decision is not None
    assert result.decision.target_weight == Decimal("0.1500")
