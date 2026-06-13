import pytest
import logging
import logging.handlers
import json
import sys

from backend.logging_utils import (
    get_logger,
    trade_id_var,
    ContextFilter,
    MaskingFormatter,
    JsonMaskingFormatter,
    mask_string,
)
from backend.logging_utils.logger import (
    get_logger as logger_get_logger,
    trade_id_var as logger_trade_id_var,
    ContextFilter as logger_ContextFilter,
    MaskingFormatter as logger_MaskingFormatter,
    JsonMaskingFormatter as logger_JsonMaskingFormatter,
    mask_string as logger_mask_string,
)


def test_exports():
    """Verify imports and exports from __init__.py and logger.py"""
    assert get_logger is logger_get_logger
    assert trade_id_var is logger_trade_id_var
    assert ContextFilter is logger_ContextFilter
    assert MaskingFormatter is logger_MaskingFormatter
    assert JsonMaskingFormatter is logger_JsonMaskingFormatter
    assert mask_string is logger_mask_string


def test_mask_string_non_string():
    """Verify mask_string handles non-string inputs correctly"""
    assert mask_string(123) == "123"
    assert mask_string(None) == "None"


def test_mask_string_bearer_token():
    text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
    masked = mask_string(text)
    assert "eyJhbGci" not in masked
    assert "Bearer ********" in masked


def test_mask_string_sensitive_keys():
    text = 'app_key=my_secret_key app_secret="super_secret"'
    masked = mask_string(text)
    assert "my_secret_key" not in masked
    assert "super_secret" not in masked
    assert 'app_key: "********"' in masked
    assert 'app_secret: "********"' in masked
    
    text2 = '{"kis_app_key": "key123", "password": "pass123"}'
    masked2 = mask_string(text2)
    assert "key123" not in masked2
    assert "pass123" not in masked2


def test_mask_string_account_number():
    text = "Account: 12345678-01"
    masked = mask_string(text)
    assert "12345678-01" not in masked
    assert "********-**" in masked


def test_context_filter_and_trade_id_var():
    """Verify that setting trade_id_var correctly propagates context via ContextFilter"""
    token = trade_id_var.set("TRADE-123")
    try:
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0, 
            msg="test", args=(), exc_info=None
        )
        f = ContextFilter()
        f.filter(record)
        assert record.trade_id == "TRADE-123"
    finally:
        trade_id_var.reset(token)


def test_masking_formatter():
    """Verify human-readable format and sensitive data masking"""
    fmt = "%(asctime)s [%(levelname)s] [%(module)s] [trade_id=%(trade_id)s] %(message)s"
    formatter = MaskingFormatter(fmt=fmt)
    
    token = trade_id_var.set("TRADE-456")
    try:
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="test.py", lineno=10, 
            msg="Order placed with app_key=secret123", args=(), exc_info=None
        )
        record.module = "test_mod"
        formatted = formatter.format(record)
        assert "TRADE-456" in formatted
        assert "secret123" not in formatted
        assert 'app_key: "********"' in formatted
    finally:
        trade_id_var.reset(token)


def test_json_masking_formatter():
    """Verify JSON format, fields, and sensitive data masking"""
    formatter = JsonMaskingFormatter()
    
    token = trade_id_var.set("TRADE-789")
    try:
        record = logging.LogRecord(
            name="test", level=logging.ERROR, pathname="test.py", lineno=20,
            msg="Failed with password=abc", args=(), exc_info=None
        )
        record.module = "json_mod"
        record.funcName = "test_func"
        formatted = formatter.format(record)
        data = json.loads(formatted)
        
        assert data["level"] == "ERROR"
        assert data["module"] == "json_mod"
        assert data["function"] == "test_func"
        assert data["line"] == 20
        assert data["trade_id"] == "TRADE-789"
        assert "abc" not in data["message"]
        assert 'password: "********"' in data["message"]
    finally:
        trade_id_var.reset(token)


def test_json_masking_formatter_with_exception():
    formatter = JsonMaskingFormatter()
    try:
        raise ValueError("Test error")
    except ValueError:
        exc_info = sys.exc_info()
        
    record = logging.LogRecord(
        name="test", level=logging.ERROR, pathname="test.py", lineno=30,
        msg="Error occurred", args=(), exc_info=exc_info
    )
    formatted = formatter.format(record)
    data = json.loads(formatted)
    assert "exception" in data
    assert "ValueError" in data["exception"]


def test_get_logger_console():
    """Verify logger creation, console handler, and level"""
    logger = get_logger("test_basic_logger", level="DEBUG")
    assert logger.name == "test_basic_logger"
    assert logger.level == logging.DEBUG
    assert len(logger.handlers) >= 1
    assert any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler) for h in logger.handlers)


def test_get_logger_file_rotation(tmp_path):
    """Verify file handler with rotation is added when log_file is provided"""
    log_file = tmp_path / "test.log"
    logger = get_logger("test_file_logger", log_file=str(log_file))
    
    file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert len(file_handlers) == 1
    assert file_handlers[0].baseFilename == str(log_file.resolve())


def test_get_logger_json_format():
    """Verify JSON formatter is used when json_format=True"""
    logger = get_logger("test_json_logger", json_format=True)
    console_handlers = [
        h for h in logger.handlers 
        if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
    ]
    assert len(console_handlers) >= 1
    assert isinstance(console_handlers[0].formatter, JsonMaskingFormatter)


def test_get_logger_level_precedence():
    """Verify level takes precedence over log_level"""
    logger = get_logger("test_prec_logger", level="WARNING", log_level="DEBUG")
    assert logger.level == logging.WARNING
    
    logger2 = get_logger("test_prec_logger2", log_level="ERROR")
    assert logger2.level == logging.ERROR
