import json
import logging
import os
import pathlib
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from zoneinfo import ZoneInfo

# Patterns to mask sensitive data
MASK_PATTERNS = [
    # Account numbers like 12345678-01
    (re.compile(r'\b\d{8}-\d{2}\b'), '********-**'),
    # Key-value pairs for secrets, tokens, passwords, appkeys
    (re.compile(r'(secret|app_?key|token|password|account_?no|access_?token)["\']?\s*[:=]\s*["\']?([a-zA-Z0-9_\-]+)["\']?', re.IGNORECASE), r'\1: "********"'),
    # Bearer tokens
    (re.compile(r'Bearer\s+[a-zA-Z0-9_\-\.]+', re.IGNORECASE), 'Bearer ********'),
]

def mask_string(text: str) -> str:
    """Mask sensitive information in a string."""
    if not isinstance(text, str):
        return text
    for pattern, repl in MASK_PATTERNS:
        text = pattern.sub(repl, text)
    return text

class ContextFilter(logging.Filter):
    """Ensures trade_id is always present in the log record."""
    def filter(self, record):
        if not hasattr(record, 'trade_id'):
            record.trade_id = ''
        return True

class JsonMaskingFormatter(logging.Formatter):
    """JSON formatter that masks sensitive data before serialization."""
    
    def __init__(self):
        super().__init__()
        self.tz = ZoneInfo("Asia/Seoul")

    def format(self, record: logging.LogRecord) -> str:
        log_dict = {
            "timestamp": datetime.now(self.tz).isoformat(),
            "level": record.levelname,
            "module": record.module,
            "logger": record.name,
            "message": record.getMessage(),
        }
        
        if hasattr(record, "trade_id") and record.trade_id:
            log_dict["trade_id"] = record.trade_id
            
        if record.exc_info and record.exc_info[0] is not None:
            log_dict["exception"] = self.formatException(record.exc_info)
            
        # Apply mask_string to string values BEFORE json.dumps to avoid breaking JSON syntax
        for key, value in log_dict.items():
            if isinstance(value, str):
                log_dict[key] = mask_string(value)
                
        return json.dumps(log_dict, ensure_ascii=False)

class HumanReadableMaskingFormatter(logging.Formatter):
    """Human-readable formatter that masks sensitive data."""
    
    def __init__(self, fmt=None, datefmt=None, style='%'):
        super().__init__(fmt, datefmt, style)
        self.tz = ZoneInfo("Asia/Seoul")
        
    def formatTime(self, record, datefmt=None):
        dt = datetime.fromtimestamp(record.created, self.tz)
        if datefmt:
            return dt.strftime(datefmt)
        return dt.isoformat()

    def format(self, record: logging.LogRecord) -> str:
        original_msg = super().format(record)
        return mask_string(original_msg)

class TradeLoggerAdapter(logging.LoggerAdapter):
    """Logger adapter to inject trade_id context."""
    def process(self, msg, kwargs):
        extra = kwargs.get('extra', {})
        extra['trade_id'] = self.extra.get('trade_id', '')
        kwargs['extra'] = extra
        return msg, kwargs

def get_logger(name: str, trade_id: str | None = None) -> logging.Logger | TradeLoggerAdapter:
    """
    Get a configured logger with masking and context injection.
    Checks len(logger.handlers) == 0 to avoid pytest root logger interference.
    """
    logger = logging.getLogger(name)
    
    if len(logger.handlers) == 0:
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        logger.setLevel(getattr(logging, log_level, logging.INFO))
        
        trading_mode = os.getenv("TRADING_MODE", "dry_run").lower()
        is_prod = trading_mode in ("live_approval", "live_auto")
        
        logger.addFilter(ContextFilter())
        
        if is_prod:
            formatter = JsonMaskingFormatter()
        else:
            fmt = "%(asctime)s [%(levelname)s] %(name)s [trade:%(trade_id)s]: %(message)s"
            formatter = HumanReadableMaskingFormatter(fmt=fmt)
            
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
        log_dir = pathlib.Path("logs")
        try:
            log_dir.mkdir(exist_ok=True)
            file_handler = RotatingFileHandler(
                log_dir / "trading.log",
                maxBytes=10*1024*1024,
                backupCount=5,
                encoding="utf-8"
            )
            # File logs always use JSON for structured parsing
            file_handler.setFormatter(JsonMaskingFormatter())
            logger.addHandler(file_handler)
        except Exception as e:
            logger.warning(f"Could not setup file logging: {e}")
            
        logger.propagate = False

    if trade_id is not None:
        return TradeLoggerAdapter(logger, {'trade_id': trade_id})
        
    return logger
