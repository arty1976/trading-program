import pytest
import logging
import json
import io
from unittest.mock import MagicMock, patch
from backend.logging_utils.logger import log_safety_violation, get_logger, JsonMaskingFormatter

def test_log_safety_violation_payload():
    logger = get_logger("safety.violation.test1", json_format=True)
    logger.handlers.clear()
    
    mock_handler = MagicMock()
    mock_handler.level = logging.DEBUG
    logger.addHandler(mock_handler)
    
    with patch("backend.logging_utils.logger.get_logger", return_value=logger):
        log_safety_violation(
            violation_type="TEST_VIOLATION",
            severity="HIGH",
            details={"key": "value"},
            custom_field="custom_value"
        )
    
    mock_handler.handle.assert_called_once()
    record = mock_handler.handle.call_args[0][0]
    
    assert record.levelno == logging.ERROR
    assert "SAFETY VIOLATION DETECTED: TEST_VIOLATION" in record.getMessage()
    
    extra_data = getattr(record, "extra_data", None)
    assert extra_data is not None
    assert extra_data["violation_type"] == "TEST_VIOLATION"
    assert extra_data["severity"] == "HIGH"
    assert extra_data["details"] == {"key": "value"}
    assert extra_data["custom_field"] == "custom_value"


def test_log_safety_violation_json_format():
    logger = get_logger("safety.violation.test2", json_format=True)
    logger.handlers.clear()
    
    formatter = JsonMaskingFormatter()
    stream = io.StringIO()
    stream_handler = logging.StreamHandler(stream)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)
    
    with patch("backend.logging_utils.logger.get_logger", return_value=logger):
        log_safety_violation(
            violation_type="JSON_TEST",
            severity="CRITICAL",
            details={"info": "test"}
        )
    
    output = stream.getvalue()
    log_dict = json.loads(output.strip())
    
    assert log_dict["level"] == "ERROR"
    assert "SAFETY VIOLATION DETECTED: JSON_TEST" in log_dict["message"]
    assert log_dict["extra"]["violation_type"] == "JSON_TEST"
    assert log_dict["extra"]["severity"] == "CRITICAL"
    assert log_dict["extra"]["details"] == {"info": "test"}


def test_log_safety_violation_default_severity():
    logger = get_logger("safety.violation.test3", json_format=True)
    logger.handlers.clear()
    
    mock_handler = MagicMock()
    mock_handler.level = logging.DEBUG
    logger.addHandler(mock_handler)
    
    with patch("backend.logging_utils.logger.get_logger", return_value=logger):
        log_safety_violation(violation_type="DEFAULT_SEV")
    
    record = mock_handler.handle.call_args[0][0]
    extra_data = getattr(record, "extra_data", None)
    assert extra_data["severity"] == "CRITICAL"
    assert extra_data["details"] == {}
