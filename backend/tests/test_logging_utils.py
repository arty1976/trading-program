import pytest
import logging
import logging.handlers
import json
import os
import sys
import tempfile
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
def reset_trade_id():
    token = trade_id_var.set(None)
    yield
    trade_id_var.reset(token)

@pytest.fixture
def clear_loggers():
    logging.getLogger().handlers.clear()
    for name in list(logging.root.manager.loggerDict.keys()):
        logging.getLogger(name).handlers.clear()
    yield
    logging.getLogger().handlers.clear()
    for name in list(logging.root.manager.loggerDict.keys()):
        logging.getLogger(name).handlers.clear()

def test_exports():
    from backend.logging_utils import __all__
    expected = [
        "get_logger",
        "trade_id_var",
        "ContextFilter",
        "MaskingFormatter",
        "JsonMaskingFormatter",
        "mask_string",
    ]
    for name in expected:
        assert name in __all__

def test_mask_string_non_string():
    assert mask_string(123) == "123"
    assert mask_string(None) == "None"

def test_mask_string_bearer_token():
    text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    masked = mask_string(text)
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in masked
    assert "Bearer ********" in masked

def test_mask_string_json_sensitive_keys():
    text = '{"app_key": "my_secret_key", "password": "super_secret", "normal": "value"}'
    masked = mask_string(text)
    assert "my_secret_key" not in masked
    assert "super_secret" not in masked
    assert "********" in masked
    assert "value" in masked

def test_mask_string_plain_text_sensitive_keys():
    text = "app_key=my_secret_key password:super_secret"
    masked = mask_string(text)
    assert "my_secret_key" not in masked
    assert "super_secret" not in masked
    assert "********" in masked

def test_mask_string_account_number():
    text = "Account: 12345678-01"
    masked = mask_string(text)
    assert "12345678-01" not in masked
    assert "********-**" in masked

def test_context_filter_injects_trade_id():
    trade_id_var.set("trade-123")
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0, msg="test", args=(), exc_info=None
    )
    f = ContextFilter()
    f.filter(record)
    assert record.trade_id == "trade-123"

def test_context_filter_default_trade_id():
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0, msg="test", args=(), exc_info=None
    )
    f = ContextFilter()
    f.filter(record)
    assert record.trade_id is None

def test_masking_formatter():
    formatter = MaskingFormatter()
    trade_id_var.set("T-999")
    record = logging.LogRecord(
        name="test_mod", level=logging.INFO, pathname="", lineno=0, 
        msg="Login with password=secret123", args=(), exc_info=None
    )
    formatted = formatter.format(record)
    assert "secret123" not in formatted
    assert "********" in formatted
    assert "T-999" in formatted
    assert "INFO" in formatted
    assert "test_mod" in formatted

def test_masking_formatter_no_trade_id():
    formatter = MaskingFormatter()
    record = logging.LogRecord(
        name="test_mod", level=logging.INFO, pathname="", lineno=0, 
        msg="Hello", args=(), exc_info=None
    )
    formatted = formatter.format(record)
    assert " | - | " in formatted

def test_json_masking_formatter():
    formatter = JsonMaskingFormatter()
    trade_id_var.set("T-888")
    record = logging.LogRecord(
        name="test_mod", level=logging.ERROR, pathname="", lineno=0, 
        msg="Error with app_key=ABC123", args=(), exc_info=None
    )
    formatted = formatter.format(record)
    log_obj = json.loads(formatted)
    
    assert log_obj["level"] == "ERROR"
    assert "module" in log_obj
    assert log_obj["logger"] == "test_mod"
    assert log_obj["trade_id"] == "T-888"
    assert "ABC123" not in log_obj["message"]
    assert "********" in log_obj["message"]
    assert "timestamp" in log_obj

def test_json_masking_formatter_with_exception():
    formatter = JsonMaskingFormatter()
    exc_info = None
    try:
        raise ValueError("Secret password=xyz")
    except ValueError:
        exc_info = sys.exc_info()
        
    record = logging.LogRecord(
        name="test_mod", level=logging.ERROR, pathname="", lineno=0, 
        msg="Error occurred", args=(), exc_info=exc_info
    )
    formatted = formatter.format(record)
    log_obj = json.loads(formatted)
    
    assert "exception" in log_obj
    assert "xyz" not in log_obj["exception"]
    assert "********" in log_obj["exception"]

def test_get_logger_console(clear_loggers):
    logger = get_logger("test_console", level="DEBUG")
    assert logger.level == logging.DEBUG
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0], logging.StreamHandler)
    assert isinstance(logger.handlers[0].formatter, MaskingFormatter)

def test_get_logger_json_format(clear_loggers):
    logger = get_logger("test_json", json_format=True)
    assert isinstance(logger.handlers[0].formatter, JsonMaskingFormatter)

def test_get_logger_file(clear_loggers):
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        log_file = tf.name
        
    try:
        logger = get_logger("test_file", log_file=log_file)
        assert len(logger.handlers) == 2
        file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
        assert len(file_handlers) == 1
        assert file_handlers[0].baseFilename == os.path.abspath(log_file)
    finally:
        if os.path.exists(log_file):
            os.remove(log_file)

def test_get_logger_level_precedence(clear_loggers):
    logger = get_logger("test_level", level="WARNING", log_level="DEBUG")
    assert logger.level == logging.WARNING

def test_get_logger_log_level_fallback(clear_loggers):
    logger = get_logger("test_level_fallback", log_level="ERROR")
    assert logger.level == logging.ERROR

def test_get_logger_default_level(clear_loggers):
    logger = get_logger("test_default_level")
    assert logger.level == logging.INFO

def test_get_logger_no_duplicate_handlers(clear_loggers):
    logger1 = get_logger("test_dup")
    logger2 = get_logger("test_dup")
    assert logger1 is logger2
    assert len(logger1.handlers) == 1
