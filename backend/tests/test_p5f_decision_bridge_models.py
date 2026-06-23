from datetime import timedelta

import pytest

from backend.ai.decision_bridge_models import (
    AI_DECISION_BRIDGE_SCHEMA_VERSION,
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeStatus,
    TargetWeightBoundedDecision,
    assert_decision_bridge_safe,
)
from backend.tests.p5f_fixtures import FIXED_NOW, p5f_target_snapshot, valid_bridge_decision


def test_bounded_decision_model_accepts_safe_bridge_fields():
    snapshot = p5f_target_snapshot()
    decision = TargetWeightBoundedDecision.model_validate(valid_bridge_decision(snapshot))
    assert decision.symbol == "005930"
    assert decision.strategy_id == "strategy-p5e"
    assert decision.bridge_status is AIDecisionBridgeStatus.PASS
    assert decision.bridge_reason_codes == [
        AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS
    ]
    assert AI_DECISION_BRIDGE_SCHEMA_VERSION == "p5f.v1"


def test_model_rejects_extra_unsafe_fields():
    payload = valid_bridge_decision()
    payload["broker_order_id"] = "abc"
    with pytest.raises(ValueError):
        TargetWeightBoundedDecision.model_validate(payload)


def test_safe_guard_rejects_executable_secret_and_raw_response_keys():
    with pytest.raises(ValueError, match="Executable field"):
        assert_decision_bridge_safe({"quantity": 10})
    with pytest.raises(ValueError, match="Executable field"):
        assert_decision_bridge_safe({"broker_order_id": "abc"})
    with pytest.raises(ValueError, match="Executable field"):
        assert_decision_bridge_safe({"account_no": "123"})
    with pytest.raises(ValueError, match="Executable field"):
        assert_decision_bridge_safe({"hashkey": "hash"})
    with pytest.raises(ValueError, match="Executable field"):
        assert_decision_bridge_safe({"tr_id": "TTTC0802U"})
    with pytest.raises(ValueError, match="Raw response field"):
        assert_decision_bridge_safe({"raw_response": {"ok": True}})
    with pytest.raises(ValueError, match="Sensitive field"):
        assert_decision_bridge_safe({"api_key": "sk-test"})


def test_valid_until_must_be_timezone_aware():
    payload = valid_bridge_decision()
    payload["valid_until"] = (FIXED_NOW + timedelta(minutes=10)).replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        TargetWeightBoundedDecision.model_validate(payload)
