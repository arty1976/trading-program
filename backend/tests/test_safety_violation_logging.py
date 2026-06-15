import logging
import pytest
from backend.logging_utils import log_safety_violation, get_logger


class CaptureHandler(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []
        
    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def capture_handler():
    logger = get_logger("safety.violation")
    original_level = logger.level
    original_disabled = logger.disabled
    logger.setLevel(logging.DEBUG)
    logger.disabled = False
    handler = CaptureHandler()
    logger.addHandler(handler)
    yield handler
    logger.removeHandler(handler)
    logger.setLevel(original_level)
    logger.disabled = original_disabled
    handler.records.clear()


def test_log_safety_violation_captures_extra_data(capture_handler):
    log_safety_violation(
        violation_type="TEST_VIOLATION",
        severity="HIGH",
        details={"key": "value"},
        custom_kwarg="custom_value"
    )
    
    assert len(capture_handler.records) == 1
    record = capture_handler.records[0]
    assert record.levelno == logging.ERROR
    assert "SAFETY VIOLATION DETECTED: TEST_VIOLATION" in record.getMessage()
    
    extra_data = getattr(record, "extra_data", None)
    assert extra_data is not None
    assert extra_data["violation_type"] == "TEST_VIOLATION"
    assert extra_data["severity"] == "HIGH"
    assert extra_data["details"] == {"key": "value"}
    assert extra_data["custom_kwarg"] == "custom_value"


def test_log_safety_violation_default_severity(capture_handler):
    log_safety_violation(violation_type="DEFAULT_SEV_TEST")
    
    assert len(capture_handler.records) == 1
    record = capture_handler.records[0]
    extra_data = getattr(record, "extra_data", None)
    assert extra_data["severity"] == "CRITICAL"
    assert extra_data["details"] == {}
