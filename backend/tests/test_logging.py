import json
import logging
import sys
import pytest
from unittest.mock import MagicMock
from logging.handlers import RotatingFileHandler

from backend.logging import (
    get_logger,
    JsonMaskingFormatter,
    HumanReadableMaskingFormatter,
    TradeLoggerAdapter,
    mask_string,
)
from backend.logging.logger import ContextFilter


class TestMaskString:
    def test_masks_account_number(self):
        text = "Account: 12345678-01"
        assert mask_string(text) == "Account: ********-**"

    def test_masks_key_value_secrets(self):
        text = 'app_key="my_secret_key", password: "super_secret"'
        masked = mask_string(text)
        assert "my_secret_key" not in masked
        assert "super_secret" not in masked
        assert 'app_key: "********"' in masked
        assert 'password: "********"' in masked

    def test_masks_bearer_token(self):
        text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        assert mask_string(text) == "Authorization: Bearer ********"

    def test_non_string_input(self):
        assert mask_string(123) == 123
        assert mask_string(None) is None


class TestJsonMaskingFormatter:
    def test_formats_valid_json(self):
        formatter = JsonMaskingFormatter()
        record = logging.LogRecord(
            name="test_logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=1,
            msg="Test message",
            args=(),
            exc_info=None,
        )
        record.trade_id = "T123"
        output = formatter.format(record)
        parsed = json.loads(output)
        
        assert parsed["level"] == "INFO"
        assert parsed["module"] == "test"
        assert parsed["logger"] == "test_logger"
        assert parsed["message"] == "Test message"
        assert parsed["trade_id"] == "T123"
        assert "timestamp" in parsed

    def test_masks_sensitive_data_in_json(self):
        formatter = JsonMaskingFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=1,
            msg="Logging password: 'my_secret_pass'", args=(), exc_info=None
        )
        output = formatter.format(record)
        parsed = json.loads(output)
        assert "my_secret_pass" not in parsed["message"]
        assert "********" in parsed["message"]

    def test_no_trade_id_if_empty(self):
        formatter = JsonMaskingFormatter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=1,
            msg="msg", args=(), exc_info=None
        )
        record.trade_id = ""
        output = formatter.format(record)
        parsed = json.loads(output)
        assert "trade_id" not in parsed

    def test_json_formats_exception(self):
        formatter = JsonMaskingFormatter()
        try:
            raise ValueError("Test error with password='secret123'")
        except ValueError:
            exc_info = sys.exc_info()
            
        record = logging.LogRecord(
            name="test", level=logging.ERROR, pathname="", lineno=1,
            msg="Error occurred", args=(), exc_info=exc_info
        )
        output = formatter.format(record)
        parsed = json.loads(output)
        assert "exception" in parsed
        assert "ValueError" in parsed["exception"]
        assert "secret123" not in parsed["exception"]
        assert "********" in parsed["exception"]


class TestHumanReadableMaskingFormatter:
    def test_formats_and_masks(self):
        fmt = "%(asctime)s [%(levelname)s] %(message)s"
        formatter = HumanReadableMaskingFormatter(fmt=fmt)
        record = logging.LogRecord(
            name="test", level=logging.WARNING, pathname="", lineno=1,
            msg="Token is Bearer abc123xyz", args=(), exc_info=None
        )
        output = formatter.format(record)
        assert "WARNING" in output
        assert "abc123xyz" not in output
        assert "Bearer ********" in output

    def test_human_readable_time_format(self):
        fmt = "%(asctime)s %(message)s"
        formatter = HumanReadableMaskingFormatter(fmt=fmt)
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=1,
            msg="msg", args=(), exc_info=None
        )
        output = formatter.format(record)
        # isoformat contains 'T'
        assert "T" in output


class TestContextFilter:
    def test_adds_trade_id_if_missing(self):
        f = ContextFilter()
        record = logging.LogRecord(
            name="test", level=logging.INFO, pathname="", lineno=1,
            msg="msg", args=(), exc_info=None
        )
        assert not hasattr(record, "trade_id")
        f.filter(record)
        assert hasattr(record, "trade_id")
        assert record.trade_id == ""


class TestTradeLoggerAdapter:
    def test_injects_trade_id(self):
        logger = logging.getLogger("test_adapter")
        adapter = TradeLoggerAdapter(logger, {"trade_id": "T999"})
        
        handler = MagicMock()
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        
        adapter.info("Test message")
        
        args, kwargs = handler.handle.call_args
        record = args[0]
        assert record.trade_id == "T999"
        logger.removeHandler(handler)


class TestGetLogger:
    def test_dev_mode_uses_human_readable_console(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("TRADING_MODE", "dry_run")
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        
        logger_name = "test_dev_logger"
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        
        result = get_logger(logger_name)
        
        assert isinstance(result, logging.Logger)
        assert result.level == logging.DEBUG
        
        console_handlers = [h for h in result.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)]
        assert len(console_handlers) == 1
        assert isinstance(console_handlers[0].formatter, HumanReadableMaskingFormatter)
        
        file_handlers = [h for h in result.handlers if isinstance(h, logging.FileHandler)]
        assert len(file_handlers) == 1
        assert isinstance(file_handlers[0].formatter, JsonMaskingFormatter)

    def test_prod_mode_uses_json_console(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("TRADING_MODE", "live_approval")
        
        logger_name = "test_prod_logger"
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        
        result = get_logger(logger_name)
        
        console_handlers = [h for h in result.handlers if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)]
        assert len(console_handlers) == 1
        assert isinstance(console_handlers[0].formatter, JsonMaskingFormatter)

    def test_returns_adapter_when_trade_id_provided(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        logger_name = "test_adapter_logger"
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        
        result = get_logger(logger_name, trade_id="T100")
        assert isinstance(result, TradeLoggerAdapter)
        assert result.extra["trade_id"] == "T100"

    def test_file_rotation_config(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        logger_name = "test_rotation_logger"
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        
        get_logger(logger_name)
        
        file_handlers = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)]
        assert len(file_handlers) == 1
        fh = file_handlers[0]
        assert fh.maxBytes == 10 * 1024 * 1024
        assert fh.backupCount == 5

    def test_log_level_defaults_to_info(self, monkeypatch, tmp_path):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("LOG_LEVEL", raising=False)
        logger_name = "test_default_level"
        logger = logging.getLogger(logger_name)
        logger.handlers.clear()
        
        get_logger(logger_name)
        assert logger.level == logging.INFO
