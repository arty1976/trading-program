import pytest
import backend.utils as utils

def test_exports():
    assert hasattr(utils, 'now_kst')
    assert hasattr(utils, 'today_kst')
    assert hasattr(utils, 'to_kst')
    assert hasattr(utils, 'is_trading_day')
    assert hasattr(utils, 'is_market_open')
    
    assert hasattr(utils, 'TradingSystemError')
    assert hasattr(utils, 'ConfigurationError')
    assert hasattr(utils, 'DataQualityError')
    assert hasattr(utils, 'BrokerAPIError')
    assert hasattr(utils, 'RiskLimitExceededError')
    assert hasattr(utils, 'OrderValidationError')
    
    assert hasattr(utils, 'strict_types')
    assert hasattr(utils, 'retry')
