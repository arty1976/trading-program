class TradingSystemError(Exception):
    """Base exception for all trading system errors."""
    pass

class ConfigurationError(TradingSystemError):
    """Raised when there is an error in system configuration."""
    pass

class DataQualityError(TradingSystemError):
    """Raised when data is missing, invalid, or fails quality checks."""
    pass

class BrokerAPIError(TradingSystemError):
    """Raised when an external broker API call fails."""
    pass

class RiskLimitExceededError(TradingSystemError):
    """Raised when a risk limit or threshold is breached."""
    pass

class OrderExecutionError(TradingSystemError):
    """Raised when an order fails to execute or is rejected."""
    pass

class DatabaseError(TradingSystemError):
    """Raised on database connection or query failures."""
    pass
