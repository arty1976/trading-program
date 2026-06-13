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

class TestExceptions:
    def test_inheritance(self):
        assert issubclass(ConfigurationError, TradingSystemError)
        assert issubclass(DataQualityError, TradingSystemError)
        assert issubclass(APIConnectionError, TradingSystemError)
        assert issubclass(OrderExecutionError, TradingSystemError)
        assert issubclass(RiskLimitExceededError, TradingSystemError)
        assert issubclass(AuthenticationError, TradingSystemError)

    def test_raise_and_catch_base(self):
        with pytest.raises(TradingSystemError):
            raise ConfigurationError("config error")
            
        with pytest.raises(TradingSystemError):
            raise DataQualityError("data error")
            
        with pytest.raises(TradingSystemError):
            raise RiskLimitExceededError("risk limit")
