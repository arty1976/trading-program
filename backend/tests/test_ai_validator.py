import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pydantic import ValidationError
from unittest.mock import patch

from backend.ai.validator import AIDecisionValidator, AIDecisionPayload, ALLOWED_DECISION_TYPES

KST = ZoneInfo("Asia/Seoul")

@pytest.fixture
def validator():
    # Reset singleton to avoid cross-test contamination
    AIDecisionValidator._instance = None
    return AIDecisionValidator(schema_path="nonexistent_schema.json")

@pytest.fixture
def valid_decision_dict():
    now = datetime.now(KST)
    return {
        "decision_id": "dec-123",
        "symbol": "005930",
        "decision_type": "BUY",
        "confidence": 0.85,
        "reasoning": "Strong momentum and value factors.",
        "generated_at": now.isoformat(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
        "metadata": {"model_version": "v1"}
    }

def test_validate_success(validator, valid_decision_dict):
    payload = validator.validate(valid_decision_dict)
    assert isinstance(payload, AIDecisionPayload)
    assert payload.decision_id == "dec-123"
    assert payload.symbol == "005930"
    assert payload.decision_type == "BUY"
    assert payload.confidence == 0.85

def test_validate_expired_decision(validator, valid_decision_dict):
    now = datetime.now(KST)
    valid_decision_dict["generated_at"] = (now - timedelta(minutes=20)).isoformat()
    valid_decision_dict["expires_at"] = (now - timedelta(minutes=10)).isoformat()
    
    with pytest.raises(ValueError, match="has expired"):
        validator.validate(valid_decision_dict)

def test_validate_invalid_decision_type(validator, valid_decision_dict):
    valid_decision_dict["decision_type"] = "INVALID_ACTION"
    with pytest.raises(ValidationError):
        validator.validate(valid_decision_dict)

def test_validate_expires_before_generated(validator, valid_decision_dict):
    now = datetime.now(KST)
    # Set generated_at in the future, and expires_at before generated_at but still in the future
    valid_decision_dict["generated_at"] = (now + timedelta(minutes=20)).isoformat()
    valid_decision_dict["expires_at"] = (now + timedelta(minutes=10)).isoformat()
    
    with pytest.raises(ValueError, match="expires_at must be strictly after generated_at"):
        validator.validate(valid_decision_dict)

def test_validate_missing_required_fields(validator):
    incomplete = {"decision_id": "dec-123"}
    with pytest.raises(ValidationError):
        validator.validate(incomplete)

def test_validate_non_dict_input(validator):
    with pytest.raises(ValueError, match="raw_decision must be a dictionary"):
        validator.validate("not a dict")

def test_naive_datetime_gets_kst(validator, valid_decision_dict):
    # Remove timezone info by using naive datetime
    now = datetime.now()
    valid_decision_dict["generated_at"] = now.isoformat()
    valid_decision_dict["expires_at"] = (now + timedelta(minutes=10)).isoformat()
    
    payload = validator.validate(valid_decision_dict)
    assert payload.generated_at.tzinfo is not None
    assert payload.expires_at.tzinfo is not None
    assert payload.generated_at.tzinfo == KST

def test_json_schema_validation_failure(validator, valid_decision_dict):
    # Mock HAS_JSONSCHEMA and _schema to force a schema validation failure
    validator._schema = {
        "type": "object",
        "properties": {
            "confidence": {"type": "string"}  # conflict: we pass float
        },
        "required": ["confidence"]
    }
    
    try:
        import jsonschema
        with patch("backend.ai.validator.HAS_JSONSCHEMA", True):
            with patch("backend.ai.validator.jsonschema", jsonschema):
                with pytest.raises(ValueError, match="JSON Schema validation failed"):
                    validator.validate(valid_decision_dict)
    except ImportError:
        pytest.skip("jsonschema not installed")

def test_allowed_decision_types():
    assert ALLOWED_DECISION_TYPES == {"BUY", "SELL", "HOLD", "CANCEL", "NO_TRADE"}

def test_singleton_initialize():
    AIDecisionValidator._instance = None
    v1 = AIDecisionValidator.initialize(schema_path="dummy.json")
    v2 = AIDecisionValidator.initialize(schema_path="dummy.json")
    assert v1 is v2
    AIDecisionValidator._instance = None

def test_singleton_setup():
    AIDecisionValidator._instance = None
    v1 = AIDecisionValidator.setup(schema_path="dummy.json")
    v2 = AIDecisionValidator.setup(schema_path="dummy.json")
    assert v1 is v2
    AIDecisionValidator._instance = None

def test_extra_fields_forbidden(validator, valid_decision_dict):
    valid_decision_dict["unknown_field"] = "should_fail"
    with pytest.raises(ValidationError):
        validator.validate(valid_decision_dict)

def test_confidence_out_of_range(validator, valid_decision_dict):
    valid_decision_dict["confidence"] = 1.5
    with pytest.raises(ValidationError):
        validator.validate(valid_decision_dict)
        
    valid_decision_dict["confidence"] = -0.1
    with pytest.raises(ValidationError):
        validator.validate(valid_decision_dict)
