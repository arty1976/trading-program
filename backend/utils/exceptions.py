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
    """Raised when an external broker API call fails."""
    pass

class RiskLimitExceededError(TradingSystemError):
    """Raised when a risk limit is breached."""
    pass

class OrderValidationError(TradingSystemError):
    """Raised when an order fails validation checks."""
    pass


class TypeValidationError(TradingSystemError):
    """Raised when a type validation fails."""
    pass
