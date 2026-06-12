"""
Custom exception hierarchy for the trading system.
Ensures structured error handling without silent exceptions.
"""

class BaseAppError(Exception):
    """Base exception for all application-specific errors."""
    pass

class ConfigError(BaseAppError):
    """Raised when configuration is invalid or missing."""
    pass

class DataError(BaseAppError):
    """Raised on data fetching, parsing, or quality issues."""
    pass

class BrokerAPIError(BaseAppError):
    """Raised when an external broker API call fails."""
    def __init__(self, message: str, status_code: int | None = None, response_body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body

class RiskLimitExceeded(BaseAppError):
    """Raised when a risk management limit is breached."""
    pass

class OrderRejected(BaseAppError):
    """Raised when an order is rejected by OMS or the broker."""
    pass

class RetryExhausted(BaseAppError):
    """Raised when a retry mechanism exhausts all allowed attempts."""
    pass
