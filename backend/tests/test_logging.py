import pytest
import logging
import json
import os
import sys
import io
from contextvars import ContextVar

from backend.logging_utils import (
    get_logger,
    trade_id_var,
    ContextFilter,
    MaskingFormatter,
    JsonMaskingFormatter,
    mask_string,
)

@pytest.fixture(autouse=True)
def reset_logger_handlers():
    """Fixture to clear handlers from loggers after tests to prevent leakage."""
    yield
    for name in logging.root.manager.loggerDict:
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.filters.clear()

def test_exports():
    import backend.logging_utils
    assert hasattr(backend.logging_utils, "get_logger")
    assert hasattr(backend.logging_utils, "trade_id_var")
    assert hasattr(backend.logging_utils, "ContextFilter")
    assert hasattr(backend.logging_utils, "MaskingFormatter")
    assert hasattr(backend.logging_utils, "JsonMaskingFormatter")
    assert hasattr(backend.logging_utils, "mask_string")

def test_mask_string_accounts():
    assert mask_string("Account: 12345678-01") == "Account: ********-**"
    assert mask_string("Acc: 1234567890") == "Acc: **********"

def test_mask_string_key_value():
    assert mask_string("app_secret=ABC") == 'app_secret: "********"'
    assert mask_string("password: 'hunter2'") == 'password: "********"'
    assert mask_string("token=XYZ123") == 'token: "********"'
    assert mask_string("account_no=12345678-01") == 'account_no: "********"'

def test_mask_string_bearer():
    assert mask_string("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9") == "Authorization: Bearer ********"

def test_mask_string_non_string():
    assert mask_string(123) == "123"
    assert mask_string(None) == "None"

def test_context_filter():
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0, msg="test", args=(), exc_info=None
    )
    f = ContextFilter()
    
    f.filter(record)
    assert record.trade_id is None
    
    token = trade_id_var.set("TRADE-123")
    try:
        f.filter(record)
        assert record.trade_id == "TRADE-123"
    finally:
        trade_id_var.reset(token)

def test_masking_formatter():
    fmt = "%(message)s"
    formatter = MaskingFormatter(fmt=fmt)
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0, 
        msg="password=secret123", args=(), exc_info=None
    )
    out = formatter.format(record)
    assert "secret123" not in out
    assert 'password: "********"' in out

def test_json_masking_formatter():
    formatter = JsonMaskingFormatter()
    record = logging.LogRecord(
        name="test_module", level=logging.ERROR, pathname="test.py", lineno=42, 
        msg="app_key=MY_KEY_123", args=(), exc_info=None
    )
    record.funcName = "test_func"
    
    ContextFilter().filter(record)
    
    out = formatter.format(record)
    data = json.loads(out)
    
    assert data["level"] == "ERROR"
    assert data["module"] == "test_module"
    assert data["function"] == "test_func"
    assert data["line"] == 42
    assert data["trade_id"] is None
    assert "MY_KEY_123" not in data["message"]
    assert "timestamp" in data

def test_json_masking_formatter_with_exception():
    formatter = JsonMaskingFormatter()
    try:
        raise ValueError("Error with password=hunter2")
    except ValueError:
        exc_info = sys.exc_info()
        
    record = logging.LogRecord(
        name="test", level=logging.ERROR, pathname="", lineno=0,
        msg="Failed", args=(), exc_info=exc_info
    )
    ContextFilter().filter(record)
    out = formatter.format(record)
    data = json.loads(out)
    
    assert "exception" in data
    assert "hunter2" not in data["exception"]

def test_json_masking_formatter_extra_data():
    formatter = JsonMaskingFormatter()
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0,
        msg="Test", args=(), exc_info=None
    )
    record.extra_data = {"key": "value"}
    ContextFilter().filter(record)
    
    out = formatter.format(record)
    data = json.loads(out)
    assert data["extra"] == {"key": "value"}

def test_get_logger_console_text(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("LOG_FILE", raising=False)
    
    mock_stdout = io.StringIO()
    monkeypatch.setattr(sys, "stdout", mock_stdout)
    
    logger = get_logger("test_text_logger", json_format=False, log_level="DEBUG")
    
    assert len(logger.handlers) > 0
    
    token = trade_id_var.set("T-999")
    try:
        logger.debug("Debug message app_secret=ABC")
    finally:
        trade_id_var.reset(token)
        
    for h in logger.handlers:
        h.flush()
        
    output = mock_stdout.getvalue()
    assert "Debug message" in output
    assert "ABC" not in output
    assert "T-999" in output

def test_get_logger_console_json(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("LOG_FILE", raising=False)
    
    mock_stdout = io.StringIO()
    monkeypatch.setattr(sys, "stdout", mock_stdout)
    
    logger = get_logger("test_json_logger", json_format=True, log_level="INFO")
    
    logger.info("Info message token=XYZ")
    
    for h in logger.handlers:
        h.flush()
        
    output = mock_stdout.getvalue()
    lines = [line for line in output.strip().split('\n') if line.startswith('{')]
    assert len(lines) > 0
    data = json.loads(lines[-1])
    assert "XYZ" not in data["message"]
    assert data["level"] == "INFO"

def test_get_logger_file_rotation(tmp_path, monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.delenv("LOG_FILE", raising=False)
    
    log_file = tmp_path / "logs" / "test.log"
    
    logger = get_logger("test_file_logger", log_file=str(log_file), log_level="INFO")
    
    logger.info("File log message account_no=12345678-01")
    
    for handler in logger.handlers:
        handler.flush()
        
    assert log_file.exists()
    content = log_file.read_text()
    assert "File log message" in content
    assert "12345678-01" not in content

def test_get_logger_env_vars(monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.delenv("LOG_FILE", raising=False)
    
    logger = get_logger("test_env_logger_json")
    
    assert logger.level == logging.WARNING
    has_json_formatter = any(isinstance(h.formatter, JsonMaskingFormatter) for h in logger.handlers)
    assert has_json_formatter
