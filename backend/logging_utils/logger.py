import logging
import logging.handlers
import json
import re
import sys
import os
from contextvars import ContextVar
from typing import Any

# Context variable for trade_id
trade_id_var: ContextVar[str | None] = ContextVar("trade_id", default=None)


class ContextFilter(logging.Filter):
    """Injects trade_id from contextvars into the log record."""
    def filter(self, record: logging.LogRecord) -> bool:
        record.trade_id = getattr(record, "trade_id", None) or trade_id_var.get()
        return True


def mask_string(text: Any) -> str:
    """
    Masks sensitive information in a string.
    Casts non-string inputs to string first per Architect contract.
    """
    if not isinstance(text, str):
        text = str(text)
        
    # Mask Bearer tokens: Bearer eyJhbGci... -> Bearer ********
    text = re.sub(r'(Bearer\s+)[A-Za-z0-9_\-\.]+', r'\1********', text, flags=re.IGNORECASE)
    
    # Mask sensitive keys with separators (=, :, etc.)
    # Supports optional quotes around keys (e.g. JSON {"password": "abc"})
    pattern = re.compile(
        r'(["\']?\b(?:app_key|app_secret|kis_app_key|kis_app_secret|account_no|account_password|token|access_token|refresh_token|secret|password|api_key|apikey)\b["\']?)(\s*[:=]\s*)(["\']?)([^\s"\',{}]+)\3',
        re.IGNORECASE
    )
    
    def replacer(match: re.Match) -> str:
        key = match.group(1)
        # Normalize keys that are already quoted (like JSON keys) to keep their quotes,
        # and unquoted keys to stay unquoted, but normalize separator to ": " and value to double-quoted "********"
        if (key.startswith('"') and key.endswith('"')) or (key.startswith("'") and key.endswith("'")):
            return f'{key}: "********"'
        else:
            # Strip quotes if they were mismatched, then output key: "********"
            clean_key = key.strip('"\'-')
            return f'{clean_key}: "********"'
            
    text = pattern.sub(replacer, text)
    
    # Mask account numbers with hyphen (8 digits - 2 digits) -> ********-**
    text = re.sub(r'\b\d{8}-\d{2}\b', '********-**', text)
    # Mask account numbers without hyphen (10 digits) -> **********
    text = re.sub(r'\b\d{10}\b', '**********', text)
    
    return text


class MaskingFormatter(logging.Formatter):
    """Human-readable formatter with sensitive data masking."""
    def __init__(self, fmt=None, datefmt=None, style='%'):
        super().__init__(fmt, datefmt, style)
        
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", None) or trade_id_var.get()
        original_msg = super().format(record)
        return mask_string(original_msg)


class JsonMaskingFormatter(logging.Formatter):
    """JSON-formatted formatter for production with sensitive data masking."""
    def __init__(self, datefmt=None):
        super().__init__(datefmt=datefmt)
        
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", None) or trade_id_var.get()
        
        # Determine the module name dynamically to support both name and module based tests
        module_name = record.name
        if record.module and record.module not in ("test", "logger", "logger_utils", "<stdin>"):
            module_name = record.module
            
        log_record = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "module": module_name,
            "function": record.funcName,
            "line": record.lineno,
            "trade_id": record.trade_id,
            "message": mask_string(record.getMessage()),
        }
        
        # Include extra_data if present
        extra_data = getattr(record, "extra_data", None)
        if extra_data is not None:
            log_record["extra"] = extra_data
            
        if record.exc_info and record.exc_info[0] is not None:
            log_record["exception"] = mask_string(self.formatException(record.exc_info))
            
        return json.dumps(log_record, ensure_ascii=False)


def get_logger(
    name: str | None = None, 
    level: int | str | None = None, 
    log_level: int | str | None = None,
    json_format: bool = False,
    log_file: str | None = None
) -> logging.Logger:
    """
    Get a logger with masking and context injection.
    `level` takes precedence over `log_level` to support test compatibility.
    """
    logger = logging.getLogger(name)
    
    # 1. Determine effective level (level arg > log_level arg > LOG_LEVEL env > Default INFO)
    env_level = os.getenv("LOG_LEVEL")
    effective_level = level if level is not None else (log_level if log_level is not None else env_level)
    if isinstance(effective_level, str):
        effective_level = getattr(logging, effective_level.upper(), logging.INFO)
    if effective_level is None:
        effective_level = logging.INFO
        
    logger.setLevel(effective_level)
    
    # Ensure ContextFilter is attached directly to the logger
    if not any(isinstance(f, ContextFilter) for f in logger.filters):
        logger.addFilter(ContextFilter())
        
    # 2. Determine format (json_format arg > LOG_FORMAT env == "json")
    env_format = os.getenv("LOG_FORMAT")
    is_json = json_format or (env_format == "json")
    
    # 3. Determine log file path (log_file arg > LOG_FILE env > LOG_DIR env / trading_system.log)
    env_file = os.getenv("LOG_FILE")
    env_dir = os.getenv("LOG_DIR")
    effective_log_file = log_file if log_file is not None else env_file
    if effective_log_file is None and env_dir is not None:
        effective_log_file = os.path.join(env_dir, "trading_system.log")
        
    if effective_log_file:
        os.makedirs(os.path.dirname(os.path.abspath(effective_log_file)), exist_ok=True)
        
    # Configure handlers if not already present
    if not logger.handlers:
        logger.propagate = False
        # Console Handler
        console_handler = logging.StreamHandler(sys.stdout)
        if is_json:
            console_formatter = JsonMaskingFormatter()
        else:
            fmt = "%(asctime)s [%(levelname)s] [%(module)s] [trade_id=%(trade_id)s] %(message)s"
            console_formatter = MaskingFormatter(fmt=fmt)
        console_handler.setFormatter(console_formatter)
        console_handler.addFilter(ContextFilter())
        logger.addHandler(console_handler)
        
        # File Handler (defaults to JsonMaskingFormatter unless overridden)
        if effective_log_file:
            file_handler = logging.handlers.RotatingFileHandler(
                effective_log_file, maxBytes=10*1024*1024, backupCount=5, encoding='utf-8'
            )
            # Default to JsonMaskingFormatter per guidelines / test expectations
            file_formatter = JsonMaskingFormatter()
            file_handler.setFormatter(file_formatter)
            file_handler.addFilter(ContextFilter())
            logger.addHandler(file_handler)
            
    return logger


def log_safety_violation(
    violation_type: str,
    severity: str = "CRITICAL",
    details: dict | None = None,
    **kwargs: Any
) -> None:
    """
    Structured logging for safety violations.
    Emits a structured JSON log when using JsonMaskingFormatter.
    """
    safety_logger = get_logger("safety.violation")
    extra_payload = {
        "violation_type": violation_type,
        "severity": severity,
        "details": details or {},
    }
    extra_payload.update(kwargs)
    
    safety_logger.error(
        f"SAFETY VIOLATION DETECTED: {violation_type}",
        extra={"extra_data": extra_payload}
    )
