class TradingSystemError(Exception):
    """Base exception for all trading system errors."""
    pass

class ConfigurationError(TradingSystemError):
    """Raised when there is a configuration or settings error."""
    pass

class DataQualityError(TradingSystemError):
    """Raised when data is missing, invalid, or of poor quality."""
    pass

class APIConnectionError(TradingSystemError):
    """Raised when an external API connection fails."""
    pass

class KISRateLimitError(APIConnectionError):
    """Raised when KIS API Rate limits are hit (429 or msg_cd limit codes)."""
    pass

class KISResponseError(APIConnectionError):
    """Raised when KIS API response is corrupted, missing fields, or fails to parse."""
    pass

class OrderExecutionError(TradingSystemError):
    """Raised when an order execution fails."""
    pass

class KISOrderRejectedError(OrderExecutionError):
    """Raised when KIS rejects the order submission (rt_cd != 0)."""
    pass

class RiskLimitExceededError(TradingSystemError):
    """Raised when a risk limit is breached."""
    pass

class AuthenticationError(TradingSystemError):
    """Raised when authentication fails."""
    pass
