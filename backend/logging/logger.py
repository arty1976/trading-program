import logging
import logging.handlers
import json
import os
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any
import contextvars

# Context variable for trade_id injection
trade_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar('trade_id', default=None)

# Regex patterns for masking sensitive information
MASK_PATTERNS = [
    # Account number format: 12345678-01
    (re.compile(r'\b\d{8}-\d{2}\b'), '********-**'),
    # Key-Value pairs for sensitive keys (JSON, dict, or kwargs)
    (re.compile(r'(["\']?(?:secret|appkey|app_key|token|password|api_key|access_token|refresh_token|account_no|acct_no)["\']?)\s*[:=]\s*["\']?([a-zA-Z0-9_\-\.]+)["\']?', re.IGNORECASE), r'\1: "********"'),
    # Bearer tokens in headers
    (re.compile(r'(Bearer\s+)[a-zA-Z0-9_\-\.]+', re.IGNORECASE), r'\1********'),
]

def mask_string(text: str) -> str:
    """Apply masking patterns to a string."""
    if not isinstance(text, str):
        return text
    for pattern, repl in MASK_PATTERNS:
        text = pattern.sub(repl, text)
    return text

class ContextFilter(logging.Filter):
    """Injects context variables and timezone-aware timestamps into log records."""
    def filter(self, record: logging.LogRecord) -> bool:
        record.trade_id = trade_id_var.get()
        record.kst_timestamp = datetime.now(ZoneInfo("Asia/Seoul")).isoformat()
        return True

class MaskingFormatter(logging.Formatter):
    """Human-readable formatter with sensitive data masking."""
    def __init__(self, fmt: str | None = None, datefmt: str | None = None, style: str = '%'):
        super().__init__(fmt, datefmt, style)

    def format(self, record: logging.LogRecord) -> str:
        original_msg = super().format(record)
        return mask_string(original_msg)

class JsonMaskingFormatter(logging.Formatter):
    """JSON formatter for production with sensitive data masking."""
    def format(self, record: logging.LogRecord) -> str:
        log_data = {
            "timestamp": getattr(record, "kst_timestamp", datetime.now(ZoneInfo("Asia/Seoul")).isoformat()),
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "message": record.getMessage(),
            "trade_id": getattr(record, "trade_id", None),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_data["exception"] = self.formatException(record.exc_info)
        
        json_str = json.dumps(log_data, ensure_ascii=False, default=str)
        return mask_string(json_str)

def get_logger(name: str) -> logging.Logger:
    """
    Retrieves a structured logger with configurable log levels, file rotation,
    console output, and sensitive data masking.
    """
    logger = logging.getLogger(name)
    
    # Check handlers directly to avoid pytest root logger interference
    if len(logger.handlers) == 0:
        # Environment variables for configuration
        env = os.getenv("APP_ENV", os.getenv("TRADING_ENV", "development")).lower()
        log_level_str = os.getenv("LOG_LEVEL", "DEBUG").upper()
        log_level = getattr(logging, log_level_str, logging.DEBUG)
        
        logger.setLevel(log_level)
        
        # Context Filter
        context_filter = ContextFilter()
        logger.addFilter(context_filter)
        
        fmt = "%(asctime)s [%(levelname)s] [%(module)s:%(lineno)d] [trade_id:%(trade_id)s] %(message)s"
        datefmt = "%Y-%m-%d %H:%M:%S"
        
        # Console Handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        
        if env in ("production", "prod"):
            console_handler.setFormatter(JsonMaskingFormatter())
        else:
            console_handler.setFormatter(MaskingFormatter(fmt=fmt, datefmt=datefmt))
            
        logger.addHandler(console_handler)
        
        # File Handler with Rotation
        log_dir = os.getenv("LOG_DIR", "logs")
        try:
            os.makedirs(log_dir, exist_ok=True)
        except OSError:
            # If we can't create the log dir, we still want the console handler to work
            pass
        else:
            safe_name = name.replace('.', '_').replace('/', '_')
            log_file = os.path.join(log_dir, f"{safe_name}.log")
            
            file_handler = logging.handlers.RotatingFileHandler(
                log_file, maxBytes=10*1024*1024, backupCount=5, encoding="utf-8"
            )
            file_handler.setLevel(log_level)
            
            if env in ("production", "prod"):
                file_handler.setFormatter(JsonMaskingFormatter())
            else:
                file_handler.setFormatter(MaskingFormatter(fmt=fmt, datefmt=datefmt))
                
            logger.addHandler(file_handler)
        
        # Prevent propagation to root logger to avoid duplicate logs
        logger.propagate = False

    return logger
