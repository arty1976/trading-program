from backend.utils import (
    now_kst,
    today_kst,
    to_kst,
    is_trading_day,
    is_market_open,
    KST,
    TradingSystemError,
    ConfigurationError,
    DataQualityError,
    BrokerAPIError,
    RiskLimitExceededError,
    OrderValidationError,
    strict_types,
    retry,
    TypeValidationError,
)

def test_imports():
    assert callable(now_kst)
    assert callable(today_kst)
    assert callable(to_kst)
    assert callable(is_trading_day)
    assert callable(is_market_open)
    assert KST is not None
    
    assert issubclass(TradingSystemError, Exception)
    assert issubclass(ConfigurationError, TradingSystemError)
    assert issubclass(DataQualityError, TradingSystemError)
    assert issubclass(BrokerAPIError, TradingSystemError)
    assert issubclass(RiskLimitExceededError, TradingSystemError)
    assert issubclass(OrderValidationError, TradingSystemError)
    
    assert callable(strict_types)
    assert callable(retry)
    assert issubclass(TypeValidationError, TradingSystemError)
