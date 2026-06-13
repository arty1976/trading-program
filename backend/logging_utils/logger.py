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


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get())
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
    
    # Mask keys with separators (=, :, etc.)
    # e.g., app_key=my_secret -> app_key=********
    # kis_app_key: abc -> kis_app_key: ********
    # "app_secret": "super" -> "app_secret": "********"
    pattern = re.compile(
        r'([\'"]?[^\'":=\s]*?(?:secret|appkey|token|password|account_no|account|app_key|app_secret|kis_app_key|kis_app_secret|kis_account_no|kis_account_password|access_token)[^\'":=\s]*?[\'"]?)'
        r'(\s*[:=]\s*)'
        r'([\'"]?)'
        r'([^\'"\s,}\]]+)'
        r'(\3)',
        re.IGNORECASE
    )
    
    text = pattern.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}********{m.group(5)}", text)
    
    # Mask account numbers (e.g., 12345678-01)
    text = re.sub(r'\b\d{8}-\d{2}\b', '********-**', text)
    
    return text


class MaskingFormatter(logging.Formatter):
    def __init__(self, fmt=None, datefmt=None, style='%'):
        super().__init__(fmt, datefmt, style)
        
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get())
        original_msg = super().format(record)
        return mask_string(original_msg)


class JsonMaskingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.trade_id = getattr(record, "trade_id", trade_id_var.get())
        
        log_record = {
            "timestamp": datetime.now(KST).isoformat(),
            "level": record.levelname,
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
            "trade_id": record.trade_id,
            "message": mask_string(record.getMessage()),
        }
        
        if record.exc_info and record.exc_info[0] is not None:
            log_record["exception"] = self.formatException(record.exc_info)
            
        return json.dumps(log_record, ensure_ascii=False)


def get_logger(
    name: str | None = None,
    level: int | str | None = None,
    log_level: int | str | None = None,
    json_format: bool = False,
    log_file: str | None = None,
) -> logging.Logger:
    """
    Returns a configured logger instance.
    
    Args:
        name: Logger name.
        level: Log level (takes precedence over log_level per Architect contract).
        log_level: Alternative log level parameter for compatibility.
        json_format: If True, uses JSON formatting.
        log_file: If provided, adds a rotating file handler.
    """
    effective_level = level if level is not None else log_level
    if effective_level is None:
        effective_level = logging.INFO
        
    if isinstance(effective_level, str):
        effective_level = getattr(logging, effective_level.upper(), logging.INFO)
        
    logger = logging.getLogger(name)
    logger.setLevel(effective_level)
    
    # Prevent adding multiple handlers if already configured
    if not logger.handlers:
        context_filter = ContextFilter()
        logger.addFilter(context_filter)
        
        # Console Handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(effective_level)
        
        if json_format:
            formatter = JsonMaskingFormatter()
        else:
            fmt = "%(asctime)s [%(levelname)s] [%(module)s] [trade_id:%(trade_id)s] %(message)s"
            formatter = MaskingFormatter(fmt=fmt, datefmt="%Y-%m-%d %H:%M:%S")
            
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
        # File Handler (Optional)
        if log_file:
            file_handler = logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=10 * 1024 * 1024,  # 10MB
                backupCount=5,
                encoding="utf-8"
            )
            file_handler.setLevel(effective_level)
            file_formatter = JsonMaskingFormatter() if json_format else MaskingFormatter(
                fmt="%(asctime)s [%(levelname)s] [%(module)s] [trade_id:%(trade_id)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S"
            )
            file_handler.setFormatter(file_formatter)
            logger.addHandler(file_handler)
            
    return logger
