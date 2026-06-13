import pytest
import logging
import logging.handlers
import json
import sys
from pathlib import Path

from backend.logging_utils import (
    get_logger,
    trade_id_var,
    ContextFilter,
    MaskingFormatter,
    JsonMaskingFormatter,
    mask_string,
)
import backend.logging_utils as logging_module


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ["LOG_LEVEL", "LOG_FORMAT", "LOG_DIR"]:
        monkeypatch.delenv(var, raising=False)


@pytest.fixture
def temp_log_dir(tmp_path, monkeypatch):
    log_dir = tmp_path / "logs"
    monkeypatch.setenv("LOG_DIR", str(log_dir))
    return log_dir


def test_exports():
    assert hasattr(logging_module, "get_logger")
    assert hasattr(logging_module, "trade_id_var")
    assert hasattr(logging_module, "ContextFilter")
    assert hasattr(logging_module, "MaskingFormatter")
    assert hasattr(logging_module, "JsonMaskingFormatter")
    assert hasattr(logging_module, "mask_string")


class TestMaskString:
    def test_mask_account_number(self):
        assert "********-**" in mask_string("Account: 12345678-01")
        assert "**********" in mask_string("Account: 1234567801")
        
    def test_mask_api_keys(self):
        text = 'app_key="ABCD12345678", app_secret="SECRET1234"'
        masked = mask_string(text)
        assert "ABCD12345678" not in masked
        assert "SECRET1234" not in masked
        assert "********" in masked
        
    def test_mask_password(self):
        text = "password: mysecretpassword"
        masked = mask_string(text)
        assert "mysecretpassword" not in masked
        
    def test_mask_bearer_token(self):
        text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        masked = mask_string(text)
        assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in masked
        assert "Bearer ********" in masked
        
    def test_non_string_input(self):
        assert mask_string(123) == "123"
        assert mask_string(None) == "None"


class TestContextFilter:
    def test_injects_trade_id(self):
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="test", args=(), exc_info=None
        )
        token = trade_id_var.set("TRADE-123")
        try:
            f = ContextFilter()
            assert f.filter(record) is True
            assert record.trade_id == "TRADE-123"
        finally:
            trade_id_var.reset(token)
            
    def test_default_trade_id_is_none(self):
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="test", args=(), exc_info=None
        )
        f = ContextFilter()
        f.filter(record)
        assert record.trade_id is None


class TestMaskingFormatter:
    def test_formats_and_masks(self):
        fmt = "%(message)s"
        formatter = MaskingFormatter(fmt=fmt)
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="Password is password=SuperSecret123", args=(), exc_info=None
        )
        record.trade_id = None
        out = formatter.format(record)
        assert "SuperSecret123" not in out
        assert "********" in out

    def test_masks_args_dict(self):
        fmt = "%(message)s"
        formatter = MaskingFormatter(fmt=fmt)
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="Data: %(pwd)s", args=({"pwd": "password=Secret"},), exc_info=None
        )
        record.trade_id = None
        out = formatter.format(record)
        assert "Secret" not in out

    def test_masks_args_tuple(self):
        fmt = "%(message)s"
        formatter = MaskingFormatter(fmt=fmt)
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="Data: %s", args=("password=Secret",), exc_info=None
        )
        record.trade_id = None
        out = formatter.format(record)
        assert "Secret" not in out


class TestJsonMaskingFormatter:
    def test_valid_json_and_masks(self):
        formatter = JsonMaskingFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="test.py", lineno=42,
            msg="Login with password=MySecret", args=(), exc_info=None
        )
        record.trade_id = "T-999"
        out = formatter.format(record)
        data = json.loads(out)
        
        assert data["level"] == "INFO"
        assert data["module"] == "test"
        assert data["line"] == 42
        assert data["trade_id"] == "T-999"
        assert "MySecret" not in data["message"]
        assert "********" in data["message"]
        assert "timestamp" in data
        
    def test_exception_info(self):
        formatter = JsonMaskingFormatter()
        try:
            raise ValueError("Error with password=Secret123")
        except ValueError:
            exc_info = sys.exc_info()
            
        record = logging.LogRecord(
            name="test", level=logging.ERROR, pathname="test.py", lineno=42,
            msg="Failed", args=(), exc_info=exc_info
        )
        record.trade_id = None
        out = formatter.format(record)
        data = json.loads(out)
        
        assert "exception" in data
        assert "Secret123" not in data["exception"]
        assert "********" in data["exception"]


class TestGetLogger:
    def test_creates_handlers(self, temp_log_dir):
        logger = get_logger("test_logger_1")
        assert len(logger.handlers) == 2
        
        stream_handlers = [h for h in logger.handlers if not isinstance(h, logging.FileHandler)]
        file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
        
        assert len(stream_handlers) == 1
        assert len(file_handlers) == 1
        
    def test_file_handler_uses_json(self, temp_log_dir):
        logger = get_logger("test_logger_2")
        file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
        assert isinstance(file_handlers[0].formatter, JsonMaskingFormatter)
        
    def test_console_handler_default_text(self, temp_log_dir):
        logger = get_logger("test_logger_3")
        stream_handlers = [h for h in logger.handlers if not isinstance(h, logging.FileHandler)]
        assert isinstance(stream_handlers[0].formatter, MaskingFormatter)
        
    def test_console_handler_json_env(self, temp_log_dir, monkeypatch):
        monkeypatch.setenv("LOG_FORMAT", "json")
        logger = get_logger("test_logger_4")
        stream_handlers = [h for h in logger.handlers if not isinstance(h, logging.FileHandler)]
        assert isinstance(stream_handlers[0].formatter, JsonMaskingFormatter)
        
    def test_log_level_env(self, temp_log_dir, monkeypatch):
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        logger = get_logger("test_logger_5")
        assert logger.level == logging.DEBUG
        
    def test_idempotency(self, temp_log_dir):
        logger1 = get_logger("test_logger_6")
        count1 = len(logger1.handlers)
        logger2 = get_logger("test_logger_6")
        count2 = len(logger2.handlers)
        assert count1 == count2
        assert logger1 is logger2
        
    def test_propagation_false(self, temp_log_dir):
        logger = get_logger("test_logger_7")
        assert logger.propagate is False
        
    def test_context_filter_attached(self, temp_log_dir):
        logger = get_logger("test_logger_8")
        filters = [f for f in logger.filters if isinstance(f, ContextFilter)]
        assert len(filters) == 1

    def test_writes_to_file(self, temp_log_dir):
        logger = get_logger("test_logger_9")
        logger.info("Test message for file")
        
        for h in logger.handlers:
            h.flush()
            
        log_file = temp_log_dir / "trading_system.log"
        assert log_file.exists()
        content = log_file.read_text()
        assert "Test message for file" in content
