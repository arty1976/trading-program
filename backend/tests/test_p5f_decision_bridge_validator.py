from datetime import timedelta

from backend.ai.decision_bridge import bridge_ai_decision_to_validator
from backend.ai.decision_bridge_models import (
    AIDecisionBridgeReasonCode,
    AIDecisionBridgeStatus,
)
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.tests.p5f_fixtures import FIXED_NOW, p5f_target_snapshot, valid_bridge_decision


def _validator():
    return AIDecisionValidator(
        settings=Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV=""),
        now_provider=lambda: FIXED_NOW,
    )


def test_valid_bridge_decision_passes_existing_ai_validator():
    snapshot = p5f_target_snapshot()
    result = bridge_ai_decision_to_validator(
        valid_bridge_decision(snapshot),
        snapshot,
        _validator(),
    )
    assert result.status is AIDecisionBridgeStatus.PASS
    assert result.validator_result is not None
    assert result.validator_result.status == "PASS"
    assert result.network_calls == 0


def test_validator_rejection_propagates_as_bridge_fail():
    snapshot = p5f_target_snapshot()
    payload = valid_bridge_decision(snapshot)
    payload["valid_until"] = (FIXED_NOW - timedelta(minutes=1)).isoformat()
    result = bridge_ai_decision_to_validator(payload, snapshot, _validator())
    assert result.status is AIDecisionBridgeStatus.FAIL
    assert result.reason_codes == [AIDecisionBridgeReasonCode.AI_VALIDATOR_REJECTED]
    assert result.validator_result is not None
    assert result.validator_result.status == "FAIL"


def test_bridge_failure_skips_validator():
    snapshot = p5f_target_snapshot()
    payload = valid_bridge_decision(snapshot)
    payload["target_weight"] = "0.1501"
    result = bridge_ai_decision_to_validator(payload, snapshot, _validator())
    assert result.status is AIDecisionBridgeStatus.FAIL
    assert result.reason_codes == [
        AIDecisionBridgeReasonCode.TARGET_WEIGHT_EXCEEDS_BOUND
    ]
    assert result.validator_result is None
