import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.ai.validator import (
    AIDecisionPayload,
    AIDecisionValidator,
    ALLOWED_DECISION_TYPES,
)

KST = ZoneInfo("Asia/Seoul")


@pytest.fixture
def validator():
    AIDecisionValidator._instance = None
    return AIDecisionValidator()


@pytest.fixture
def valid_decision_dict():
    return {
        "symbol": "005930",
        "name": "Samsung Electronics",
        "decision": "BUY",
        "confidence": 0.85,
        "target_weight": 0.10,
        "max_order_value": 1_000_000,
        "valid_until": (datetime.now(KST) + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
        "reason_text": "Momentum and risk checks passed.",
    }


def test_validate_success(validator, valid_decision_dict):
    payload = validator.validate(valid_decision_dict)
    assert isinstance(payload, AIDecisionPayload)
    assert payload.symbol == "005930"
    assert payload.decision == "BUY"
    assert payload.valid_until.tzinfo is not None


def test_validate_json_string_success(validator, valid_decision_dict):
    payload = validator.validate(json.dumps(valid_decision_dict))
    assert payload.symbol == "005930"


def test_validate_expired_decision(validator, valid_decision_dict):
    valid_decision_dict["valid_until"] = (
        datetime.now(KST) - timedelta(minutes=1)
    ).isoformat()
    with pytest.raises(ValueError, match="expired"):
        validator.validate(valid_decision_dict)


@pytest.mark.parametrize("decision", ["CANCEL", "NO_TRADE", "INVALID"])
def test_validate_invalid_decision_type(validator, valid_decision_dict, decision):
    valid_decision_dict["decision"] = decision
    with pytest.raises(ValueError, match="JSON Schema validation failed"):
        validator.validate(valid_decision_dict)


def test_validate_rejects_non_registry_code(validator, valid_decision_dict):
    valid_decision_dict["reason_codes"] = ["MADE_UP_REASON"]
    with pytest.raises(ValueError, match="unregistered"):
        validator.validate(valid_decision_dict)


def test_validate_rejects_non_six_digit_symbol(validator, valid_decision_dict):
    valid_decision_dict["symbol"] = "X"
    with pytest.raises(ValueError, match="JSON Schema validation failed"):
        validator.validate(valid_decision_dict)


def test_validate_requires_kst_offset(validator, valid_decision_dict):
    valid_decision_dict["valid_until"] = (
        datetime.now(KST) + timedelta(minutes=10)
    ).replace(tzinfo=None).isoformat()
    with pytest.raises(ValueError, match="JSON Schema validation failed"):
        validator.validate(valid_decision_dict)


def test_validate_rejects_confidence_below_policy(validator, valid_decision_dict):
    valid_decision_dict["confidence"] = 0.69
    with pytest.raises(ValueError, match="MIN_AI_CONFIDENCE"):
        validator.validate(valid_decision_dict)


def test_validate_rejects_order_cap_above_policy(validator, valid_decision_dict):
    valid_decision_dict["max_order_value"] = 2_000_001
    with pytest.raises(ValueError, match="MAX_SINGLE_ORDER_VALUE_KRW"):
        validator.validate(valid_decision_dict)


def test_validate_rejects_pipeline_symbol_mismatch(validator, valid_decision_dict):
    with pytest.raises(ValueError, match="does not match"):
        validator.validate(valid_decision_dict, expected_symbol="000660")


def test_validate_missing_required_fields(validator):
    with pytest.raises(ValueError, match="JSON Schema validation failed"):
        validator.validate({"symbol": "005930"})


def test_validate_malformed_json_string(validator):
    with pytest.raises(ValueError, match="Malformed Qwen JSON response"):
        validator.validate("not a dict")


def test_extra_fields_forbidden(validator, valid_decision_dict):
    valid_decision_dict["unknown_field"] = "should_fail"
    with pytest.raises(ValueError, match="JSON Schema validation failed"):
        validator.validate(valid_decision_dict)


def test_missing_schema_fails_closed(tmp_path):
    with pytest.raises(FileNotFoundError):
        AIDecisionValidator(schema_path=str(tmp_path / "missing.json"))


def test_allowed_decision_types():
    assert ALLOWED_DECISION_TYPES == {"BUY", "SELL", "HOLD", "REDUCE", "EXIT"}


def test_singleton_initialize():
    AIDecisionValidator._instance = None
    first = AIDecisionValidator.initialize()
    second = AIDecisionValidator.setup()
    assert first is second
    AIDecisionValidator._instance = None
