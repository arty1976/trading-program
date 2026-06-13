import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pydantic import ValidationError
from unittest.mock import patch, MagicMock

from backend.ai.validator import AIDecisionValidator, AIDecisionPayload, ALLOWED_DECISION_TYPES

KST = ZoneInfo("Asia/Seoul")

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
        "metadata": {"model_version": "v1.0"}
    }

class TestAIDecisionPayload:
    def test_valid_payload(self, valid_decision_dict):
        payload = AIDecisionPayload(**valid_decision_dict)
        assert payload.decision_id == "dec-123"
        assert payload.symbol == "005930"
        assert payload.decision_type == "BUY"
        assert payload.confidence == 0.85
        
    def test_expired_decision_raises_error(self, valid_decision_dict):
        now = datetime.now(KST)
        valid_decision_dict["expires_at"] = (now - timedelta(minutes=1)).isoformat()
        valid_decision_dict["generated_at"] = (now - timedelta(minutes=10)).isoformat()
        
        with pytest.raises(ValueError, match="has expired"):
            AIDecisionPayload(**valid_decision_dict)
            
    def test_expires_before_generated_raises_error(self, valid_decision_dict):
        now = datetime.now(KST)
        valid_decision_dict["generated_at"] = (now + timedelta(minutes=20)).isoformat()
        valid_decision_dict["expires_at"] = (now + timedelta(minutes=10)).isoformat()
        
        with pytest.raises(ValueError, match="expires_at must be strictly after generated_at"):
            AIDecisionPayload(**valid_decision_dict)
            
    def test_invalid_decision_type(self, valid_decision_dict):
        valid_decision_dict["decision_type"] = "INVALID_ACTION"
        with pytest.raises(ValidationError, match="Invalid decision_type"):
            AIDecisionPayload(**valid_decision_dict)
            
    def test_decision_type_case_insensitive(self, valid_decision_dict):
        valid_decision_dict["decision_type"] = "buy"
        payload = AIDecisionPayload(**valid_decision_dict)
        assert payload.decision_type == "BUY"
        
    def test_confidence_out_of_bounds(self, valid_decision_dict):
        valid_decision_dict["confidence"] = 1.5
        with pytest.raises(ValidationError):
            AIDecisionPayload(**valid_decision_dict)
            
        valid_decision_dict["confidence"] = -0.1
        with pytest.raises(ValidationError):
            AIDecisionPayload(**valid_decision_dict)
            
    def test_naive_datetime_gets_timezone(self, valid_decision_dict):
        now = datetime.now().replace(tzinfo=None)
        valid_decision_dict["generated_at"] = now.isoformat()
        valid_decision_dict["expires_at"] = (now + timedelta(minutes=10)).isoformat()
        
        payload = AIDecisionPayload(**valid_decision_dict)
        assert payload.generated_at.tzinfo is not None
        assert payload.expires_at.tzinfo is not None

    def test_missing_required_fields(self):
        with pytest.raises(ValidationError):
            AIDecisionPayload(decision_id="123")

class TestAIDecisionValidator:
    def test_singleton_initialize(self):
        AIDecisionValidator._instance = None
        v1 = AIDecisionValidator.initialize()
        v2 = AIDecisionValidator.initialize()
        assert v1 is v2
        
    def test_singleton_setup(self):
        AIDecisionValidator._instance = None
        v1 = AIDecisionValidator.setup()
        v2 = AIDecisionValidator.setup()
        assert v1 is v2

    def test_validate_success(self, valid_decision_dict):
        validator = AIDecisionValidator()
        payload = validator.validate(valid_decision_dict)
        assert isinstance(payload, AIDecisionPayload)
        assert payload.symbol == "005930"
        
    def test_validate_non_dict_raises_error(self):
        validator = AIDecisionValidator()
        with pytest.raises(ValueError, match="raw_decision must be a dictionary"):
            validator.validate("not a dict")
            
    def test_validate_expired_decision(self, valid_decision_dict):
        now = datetime.now(KST)
        valid_decision_dict["expires_at"] = (now - timedelta(minutes=1)).isoformat()
        valid_decision_dict["generated_at"] = (now - timedelta(minutes=10)).isoformat()
        
        validator = AIDecisionValidator()
        with pytest.raises(ValueError, match="has expired"):
            validator.validate(valid_decision_dict)
            
    def test_validate_with_jsonschema_mock(self, valid_decision_dict):
        validator = AIDecisionValidator()
        validator._schema = {"type": "object", "required": ["decision_id"]}
        
        mock_jsonschema = MagicMock()
        class MockValidationError(Exception):
            pass
        mock_jsonschema.exceptions.ValidationError = MockValidationError
        mock_jsonschema.validate.side_effect = MockValidationError("Mock schema error")
        
        with patch("backend.ai.validator.HAS_JSONSCHEMA", True):
            with patch("backend.ai.validator.jsonschema", mock_jsonschema):
                with pytest.raises(ValueError, match="JSON Schema validation failed"):
                    validator.validate(valid_decision_dict)

    def test_all_allowed_decision_types(self, valid_decision_dict):
        validator = AIDecisionValidator()
        for dt in ALLOWED_DECISION_TYPES:
            valid_decision_dict["decision_type"] = dt
            payload = validator.validate(valid_decision_dict)
            assert payload.decision_type == dt
