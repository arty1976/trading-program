import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .filters import SensitiveDataFilter
from .formatters import HumanReadableFormatter, JsonFormatter

_LOG_DIR = Path("logs")
_LOG_DIR.mkdir(exist_ok=True)

_initialized = False

def setup_logging(
    env: str | None = None,
    log_level: str | None = None,
    log_file: str = "trading.log"
):
    global _initialized
    if _initialized:
        return
        
    if env is None:
        env = os.getenv("APP_ENV", "development")
    if log_level is None:
        log_level = os.getenv("LOG_LEVEL", "INFO")
        
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    
    # Clear existing handlers to avoid duplicates
    if root_logger.handlers:
        root_logger.handlers.clear()
        
    sensitive_filter = SensitiveDataFilter()
    
    # Console Handler
    console_handler = logging.StreamHandler()
    if env == "production":
        console_handler.setFormatter(JsonFormatter())
    else:
        console_handler.setFormatter(HumanReadableFormatter())
    console_handler.addFilter(sensitive_filter)
    root_logger.addHandler(console_handler)
    
    # File Handler
    file_handler = RotatingFileHandler(
        _LOG_DIR / log_file,
        maxBytes=10*1024*1024,
        backupCount=5,
        encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    file_handler.addFilter(sensitive_filter)
    root_logger.addHandler(file_handler)
    
    _initialized = True

def get_logger(name: str) -> logging.Logger:
    global _initialized
    logger = logging.getLogger(name)
    
    # Crucial: check handlers directly instead of using logger.hasHandlers()
    # to avoid bypassing setup when pytest populates root handlers.
    if not _initialized:
        has_our_handler = any(
            isinstance(h, RotatingFileHandler) and h.baseFilename.endswith("trading.log")
            for h in logging.root.handlers
        )
        if not has_our_handler:
            setup_logging()
        else:
            _initialized = True
            
    return logger
