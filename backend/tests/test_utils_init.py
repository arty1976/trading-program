import pytest
from backend import utils

def test_datetime_exports():
    assert callable(utils.now_kst)
    assert callable(utils.today_kst)
    assert callable(utils.to_kst)
    assert callable(utils.is_trading_day)
    assert utils.KST is not None

def test_exception_exports():
    assert issubclass(utils.ConfigurationError, utils.TradingSystemError)
    assert issubclass(utils.DataQualityError, utils.TradingSystemError)
    assert issubclass(utils.BrokerAPIError, utils.TradingSystemError)
    assert issubclass(utils.RiskLimitExceededError, utils.TradingSystemError)
    assert issubclass(utils.DatabaseError, utils.TradingSystemError)

def test_decorator_exports():
    # Check for either strict_types or validate_types
    assert hasattr(utils, 'strict_types') or hasattr(utils, 'validate_types')

def test_retry_exports():
    # Check for either retry or retry_sync/retry_async
    has_retry = hasattr(utils, 'retry') or hasattr(utils, 'retry_sync') or hasattr(utils, 'retry_async')
    assert has_retry
