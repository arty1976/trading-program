import logging
import logging.handlers
import json
import re
import sys
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Any

# Context variable for trade_id
trade_id_var: ContextVar[str | None] = ContextVar("trade_id", default=None)

KST = ZoneInfo("Asia/Seoul")

_SENSITIVE_KEYS = r'(?:app_key|app_secret|kis_app_key|kis_app_secret|kis_account_no|kis_account_password|account_no|token|secret|password|access_token|refresh_token)'

_MASK_PATTERNS = [
    # Bearer tokens
    (re.compile(r'(Bearer\s+)\S+', re.IGNORECASE), r'\1********'),
    
    # JSON style: "key": "value" or 'key': 'value'
    (re.compile(rf'(["\']{_SENSITIVE_KEYS}["\']\s*:\s*)["\']?([^"\',\s}}\]]+)["\']?', re.IGNORECASE), r'\1"********"'),
    
    # Plain text style: key: value or key=value
    (re.compile(rf'({_SENSITIVE_KEYS}\s*[:=]\s*)\S+', re.IGNORECASE), r'\1********'),
    
    # Account number pattern (e.g., 12345678-01)
    (re.compile(r'\b\d{8}-\d{2}\b'), '********-**'),
]

def mask_string(text: Any) -> str:
    """Mask sensitive information in a string."""
    s = str(text)
    for pattern, repl in _MASK_PATTERNS:
        s = pattern.sub(repl, s)
    return s

class ContextFilter(logging.Filter):
    """Injects trade_id into log records."""
    def filter(self, record: logging.LogRecord) -> bool:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get())
        return True

class MaskingFormatter(logging.Formatter):
    """Human-readable formatter with masking."""
    def __init__(self, fmt=None, datefmt=None, style='%'):
        if fmt is None:
            fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(trade_id)s | %(message)s"
        super().__init__(fmt, datefmt, style)
        
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get()) or "-"
        original_msg = super().format(record)
        return mask_string(original_msg)

class JsonMaskingFormatter(logging.Formatter):
    """JSON formatter with masking for production."""
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get())
        
        log_obj = {
            "timestamp": datetime.now(KST).isoformat(),
            "level": record.levelname,
            "module": record.module,
            "logger": record.name,
            "trade_id": record.trade_id,
            "message": mask_string(record.getMessage()),
        }
        if record.exc_info and record.exc_info[0] is not None:
            log_obj["exception"] = mask_string(self.formatException(record.exc_info))
            
        return json.dumps(log_obj, ensure_ascii=False)

def get_logger(
    name: str | None = None,
    level: int | str | None = None,
    log_level: int | str | None = None,
    json_format: bool = False,
    log_file: str | None = None,
) -> logging.Logger:
    """
    Get a configured logger.
    `level` takes precedence over `log_level`.
    """
    logger = logging.getLogger(name)
    
    # Determine effective level
    effective_level = level if level is not None else log_level
    if effective_level is not None:
        if isinstance(effective_level, str):
            effective_level = getattr(logging, effective_level.upper(), logging.INFO)
        logger.setLevel(effective_level)
    else:
        logger.setLevel(logging.INFO)
        
    # Prevent adding multiple handlers if already configured
    if not logger.handlers:
        logger.addFilter(ContextFilter())
        
        if json_format:
            formatter = JsonMaskingFormatter()
        else:
            formatter = MaskingFormatter()
            
        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
        # File handler (optional)
        if log_file:
            file_handler = logging.handlers.RotatingFileHandler(
                log_file, maxBytes=10*1024*1024, backupCount=5, encoding="utf-8"
            )
            file_handler.setFormatter(formatter)
            logger.addHandler(file_handler)
            
    return logger
