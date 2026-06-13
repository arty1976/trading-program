class TradingSystemError(Exception):
    """Base exception for all trading system errors."""
    pass

class ConfigurationError(TradingSystemError):
    """Raised when there is a configuration or settings error."""
    pass

class DataQualityError(TradingSystemError):
    """Raised when data quality issues are detected (e.g., missing data)."""
    pass

class BrokerAPIError(TradingSystemError):
    """Raised when there is an error communicating with the broker API."""
    pass

class RiskLimitExceededError(TradingSystemError):
    """Raised when a risk limit is exceeded."""
    pass

class OrderValidationError(TradingSystemError):
    """Raised when an order fails validation."""
    pass
