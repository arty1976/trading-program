import pytest
from backend.utils.exceptions import (
    TradingSystemError,
    ConfigurationError,
    DataQualityError,
    BrokerAPIError,
    RiskLimitExceededError,
    OrderValidationError,
)

def test_exception_hierarchy():
    assert issubclass(ConfigurationError, TradingSystemError)
    assert issubclass(DataQualityError, TradingSystemError)
    assert issubclass(BrokerAPIError, TradingSystemError)
    assert issubclass(RiskLimitExceededError, TradingSystemError)
    assert issubclass(OrderValidationError, TradingSystemError)
    
    assert issubclass(TradingSystemError, Exception)

def test_raise_exceptions():
    with pytest.raises(TradingSystemError):
        raise ConfigurationError("config error")
        
    with pytest.raises(TradingSystemError):
        raise DataQualityError("data error")
        
    with pytest.raises(TradingSystemError):
        raise BrokerAPIError("broker error")
        
    with pytest.raises(TradingSystemError):
        raise RiskLimitExceededError("risk error")
        
    with pytest.raises(TradingSystemError):
        raise OrderValidationError("order error")
