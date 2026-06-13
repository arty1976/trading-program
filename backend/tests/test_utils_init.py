import backend.utils as utils

def test_exports():
    assert utils.KST is not None
    assert callable(utils.get_current_kst)
    assert callable(utils.get_today_kst)
    assert callable(utils.is_trading_day)
    assert callable(utils.is_market_open)
    assert issubclass(utils.TradingSystemError, Exception)
    assert issubclass(utils.ConfigurationError, utils.TradingSystemError)
    assert issubclass(utils.DataQualityError, utils.TradingSystemError)
    assert issubclass(utils.APIConnectionError, utils.TradingSystemError)
    assert issubclass(utils.OrderExecutionError, utils.TradingSystemError)
    assert issubclass(utils.RiskLimitExceededError, utils.TradingSystemError)
    assert issubclass(utils.AuthenticationError, utils.TradingSystemError)
    assert callable(utils.validate_types)
    assert callable(utils.retry)
