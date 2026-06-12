import pytest
import logging
import logging.handlers
import json
import io
import uuid
import unittest.mock as mock
from backend.logging.logger import (
    get_logger,
    trade_id_var,
    ContextFilter,
    MaskingFormatter,
    JsonMaskingFormatter,
    mask_string,
)

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Isolate environment variables for each test."""
    env_vars = [
        "APP_ENV", "TRADING_ENV", "LOG_LEVEL", "LOG_DIR",
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)
    yield

@pytest.fixture
def unique_logger_name():
    """Generate a unique logger name to prevent handler duplication across tests."""
    return f"test_logger_{uuid.uuid4().hex}"

# --- Masking Tests ---

def test_mask_string_account_number():
    text = "My account is 12345678-01"
    assert mask_string(text) == "My account is ********-**"

def test_mask_string_sensitive_keys():
    text = '{"app_key": "my_secret_key", "password": "12345"}'
    masked = mask_string(text)
    assert "my_secret_key" not in masked
    assert "12345" not in masked
    assert "********" in masked

def test_mask_string_bearer_token():
    text = "Authorization: Bearer abcdef123456.xyz"
    masked = mask_string(text)
    assert "abcdef123456.xyz" not in masked
    assert "Bearer ********" in masked

def test_mask_string_non_string():
    assert mask_string(123) == 123
    assert mask_string(None) is None

# --- Context Injection Tests ---

def test_context_filter_injects_trade_id_and_timestamp():
    record = logging.LogRecord(
        name="test", level=logging.INFO, pathname="", lineno=0, msg="test", args=(), exc_info=None
    )
    token = trade_id_var.set("TRADE-123")
    try:
        f = ContextFilter()
        f.filter(record)
        assert record.trade_id == "TRADE-123"
        assert hasattr(record, "kst_timestamp")
        assert "T" in record.kst_timestamp  # ISO format contains 'T'
    finally:
        trade_id_var.reset(token)

# --- Formatter & Environment Tests ---

def test_json_masking_formatter(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger = get_logger(unique_logger_name)
    
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonMaskingFormatter())
    logger.handlers = [handler]
    
    token = trade_id_var.set("T-999")
    try:
        logger.info("Test message with app_key=secret123")
    finally:
        trade_id_var.reset(token)
        
    output = stream.getvalue()
    log_data = json.loads(output)
    assert "secret123" not in output
    assert "********" in output
    assert log_data["trade_id"] == "T-999"
    assert log_data["level"] == "INFO"

def test_json_masking_formatter_with_exception(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger = get_logger(unique_logger_name)
    
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonMaskingFormatter())
    logger.handlers = [handler]
    
    try:
        raise ValueError("Test exception with password=secret")
    except ValueError:
        logger.exception("An error occurred")
        
    output = stream.getvalue()
    log_data = json.loads(output)
    assert "exception" in log_data
    assert "ValueError" in log_data["exception"]
    assert "password=secret" not in output
    assert "********" in output

def test_masking_formatter_development(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger = get_logger(unique_logger_name)
    
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    fmt = "%(asctime)s [%(levelname)s] [%(module)s:%(lineno)d] [trade_id:%(trade_id)s] %(message)s"
    handler.setFormatter(MaskingFormatter(fmt=fmt))
    logger.handlers = [handler]
    
    token = trade_id_var.set("T-888")
    try:
        logger.info("Account 12345678-01 logged in")
    finally:
        trade_id_var.reset(token)
        
    output = stream.getvalue()
    assert "12345678-01" not in output
    assert "********-**" in output
    assert "T-888" in output
    assert "[INFO]" in output

def test_default_environment_is_development(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("TRADING_ENV", raising=False)
    
    logger = get_logger(unique_logger_name)
    
    console_handlers = [h for h in logger.handlers if type(h) is logging.StreamHandler]
    assert len(console_handlers) == 1
    assert isinstance(console_handlers[0].formatter, MaskingFormatter)
    assert not isinstance(console_handlers[0].formatter, JsonMaskingFormatter)

# --- Configuration & Handler Tests ---

def test_log_level_configuration(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger = get_logger(unique_logger_name)
    assert logger.level == logging.WARNING
    
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setLevel(logging.WARNING)
    logger.handlers = [handler]
    
    logger.debug("This should not be logged")
    logger.warning("This should be logged")
    
    output = stream.getvalue()
    assert "This should not be logged" not in output
    assert "This should be logged" in output

def test_file_rotation_handler_added(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger = get_logger(unique_logger_name)
    
    file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert len(file_handlers) == 1
    
    fh = file_handlers[0]
    assert fh.maxBytes == 10 * 1024 * 1024
    assert fh.backupCount == 5
    assert str(tmp_path) in fh.baseFilename

def test_no_duplicate_handlers(unique_logger_name, monkeypatch, tmp_path):
    monkeypatch.setenv("LOG_DIR", str(tmp_path))
    
    logger1 = get_logger(unique_logger_name)
    handler_count = len(logger1.handlers)
    
    logger2 = get_logger(unique_logger_name)
    assert len(logger2.handlers) == handler_count
    assert logger1 is logger2

def test_logger_works_when_log_dir_fails(unique_logger_name, monkeypatch):
    """Ensure console logging still works if file log directory creation fails."""
    with mock.patch("os.makedirs", side_effect=OSError("Permission denied")):
        logger = get_logger(unique_logger_name)
        
    console_handlers = [h for h in logger.handlers if type(h) is logging.StreamHandler]
    assert len(console_handlers) == 1
    
    file_handlers = [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert len(file_handlers) == 0
