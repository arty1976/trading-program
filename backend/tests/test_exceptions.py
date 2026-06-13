import pytest
from backend.utils.exceptions import (
    TradingSystemError,
    ConfigurationError,
    DataQualityError,
    APIConnectionError,
    OrderExecutionError,
    RiskLimitExceededError,
    AuthenticationError,
)

def test_exception_hierarchy():
    assert issubclass(ConfigurationError, TradingSystemError)
    assert issubclass(DataQualityError, TradingSystemError)
    assert issubclass(APIConnectionError, TradingSystemError)
    assert issubclass(OrderExecutionError, TradingSystemError)
    assert issubclass(RiskLimitExceededError, TradingSystemError)
    assert issubclass(AuthenticationError, TradingSystemError)
    assert issubclass(TradingSystemError, Exception)

def test_raise_exceptions():
    with pytest.raises(TradingSystemError):
        raise ConfigurationError("config error")
        
    with pytest.raises(TradingSystemError):
        raise DataQualityError("data error")
        
    with pytest.raises(TradingSystemError):
        raise APIConnectionError("api error")
        
    with pytest.raises(TradingSystemError):
        raise OrderExecutionError("order error")
        
    with pytest.raises(TradingSystemError):
        raise RiskLimitExceededError("risk error")
        
    with pytest.raises(TradingSystemError):
        raise AuthenticationError("auth error")
