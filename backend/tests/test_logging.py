import pytest
import logging
import json
import os
import sys
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
from logging.handlers import RotatingFileHandler

from backend.logging import get_logger, set_trade_id, get_trade_id
from backend.logging.context import trade_id_var
from backend.logging.formatters import (
    mask_sensitive_data,
    HumanReadableFormatter,
    JSONFormatter,
)

@pytest.fixture(autouse=True)
def cleanup_loggers():
    yield
    for name in list(logging.root.manager.loggerDict.keys()):
        if name.startswith("test_"):
            logger = logging.getLogger(name)
            logger.handlers.clear()

@pytest.fixture
def seoul_tz():
    return ZoneInfo("Asia/Seoul")

class TestContext:
    def test_set_and_get_trade_id(self):
        assert get_trade_id() is None
        token = set_trade_id("TRD-123")
        assert get_trade_id() == "TRD-123"
        
        trade_id_var.reset(token)
        assert get_trade_id() is None

class TestMasking:
    def test_mask_account_number(self):
        text = "Account: 12345678-01"
        assert mask_sensitive_data(text) == "Account: ********-**"

    def test_mask_key_value_pairs(self):
        text = 'api_key="supersecret123", token=abc123xyz'
        masked = mask_sensitive_data(text)
        assert "supersecret123" not in masked
        assert "abc123xyz" not in masked
        assert "********" in masked

    def test_mask_bearer_token(self):
        text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5"
        masked = mask_sensitive_data(text)
        assert "eyJhbGciOiJIUzI1NiIsInR5" not in masked
        assert "Bearer ********" in masked
        
    def test_mask_non_string(self):
        assert mask_sensitive_data(123) == "123"

class TestHumanReadableFormatter:
    def test_format(self, seoul_tz):
        formatter = HumanReadableFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=0,
            msg="Test message with api_key=secret123", args=(), exc_info=None
        )
        record.created = datetime(2023, 1, 1, 12, 0, 0, tzinfo=seoul_tz).timestamp()
        
        set_trade_id("TRD-999")
        formatted = formatter.format(record)
        set_trade_id(None)
        
        assert "2023-01-01 12:00:00" in formatted
        assert "INFO" in formatted
        assert "test" in formatted
        assert "trade_id=TRD-999" in formatted
        assert "secret123" not in formatted
        assert "********" in formatted

class TestJSONFormatter:
    def test_format(self, seoul_tz):
        formatter = JSONFormatter()
        record = logging.LogRecord(
            name="test_json", level=logging.ERROR, pathname="", lineno=0,
            msg="Error with password=hunter2", args=(), exc_info=None
        )
        record.created = datetime(2023, 1, 1, 12, 0, 0, tzinfo=seoul_tz).timestamp()
        
        set_trade_id("TRD-888")
        formatted = formatter.format(record)
        set_trade_id(None)
        
        data = json.loads(formatted)
        assert data["level"] == "ERROR"
        assert data["logger"] == "test_json"
        assert data["trade_id"] == "TRD-888"
        assert "hunter2" not in data["message"]
        assert "********" in data["message"]
        assert "2023-01-01T12:00:00" in data["timestamp"]

    def test_format_with_exception(self):
        formatter = JSONFormatter()
        try:
            raise ValueError("Secret exception with token=badtoken")
        except ValueError:
            exc_info = sys.exc_info()
            
        record = logging.LogRecord(
            name="test_exc", level=logging.ERROR, pathname="", lineno=0,
            msg="Exception occurred", args=(), exc_info=exc_info
        )
        
        formatted = formatter.format(record)
        data = json.loads(formatted)
        
        assert "exception" in data
        assert "ValueError" in data["exception"]
        assert "badtoken" not in data["exception"]
        assert "********" in data["exception"]

class TestGetLogger:
    def test_development_environment(self, tmp_path):
        with patch.dict(os.environ, {"ENV": "development", "LOG_DIR": str(tmp_path), "LOG_LEVEL": "DEBUG"}, clear=False):
            logger = get_logger("test_dev")
            
            assert logger.level == logging.DEBUG
            assert len(logger.handlers) == 2
            
            console_handler = next(h for h in logger.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler))
            file_handler = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
            
            assert isinstance(console_handler.formatter, HumanReadableFormatter)
            assert isinstance(file_handler.formatter, JSONFormatter)
            assert file_handler.maxBytes == 10 * 1024 * 1024
            assert file_handler.backupCount == 5

    def test_production_environment(self, tmp_path):
        with patch.dict(os.environ, {"ENV": "production", "LOG_DIR": str(tmp_path), "LOG_LEVEL": "INFO"}, clear=False):
            logger = get_logger("test_prod")
            
            assert logger.level == logging.INFO
            console_handler = next(h for h in logger.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, RotatingFileHandler))
            assert isinstance(console_handler.formatter, JSONFormatter)

    def test_no_duplicate_handlers(self, tmp_path):
        with patch.dict(os.environ, {"ENV": "development", "LOG_DIR": str(tmp_path)}, clear=False):
            logger1 = get_logger("test_dup")
            logger2 = get_logger("test_dup")
            
            assert logger1 is logger2
            assert len(logger1.handlers) == 2

    def test_file_handler_failure(self, tmp_path):
        with patch.dict(os.environ, {"ENV": "development", "LOG_LEVEL": "INFO", "LOG_DIR": str(tmp_path)}, clear=False):
            with patch("backend.logging.logger.RotatingFileHandler", side_effect=PermissionError("Access denied")):
                logger = get_logger("test_fail_file")
                
                assert len(logger.handlers) == 1
                assert isinstance(logger.handlers[0], logging.StreamHandler)
