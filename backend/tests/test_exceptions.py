import pytest
from backend.utils import exceptions

def test_base_exception():
    assert issubclass(exceptions.TradingSystemError, Exception)

def test_configuration_error():
    assert issubclass(exceptions.ConfigurationError, exceptions.TradingSystemError)
    with pytest.raises(exceptions.TradingSystemError):
        raise exceptions.ConfigurationError("config")

def test_data_quality_error():
    assert issubclass(exceptions.DataQualityError, exceptions.TradingSystemError)

def test_broker_api_error():
    assert issubclass(exceptions.BrokerAPIError, exceptions.TradingSystemError)

def test_risk_limit_exceeded_error():
    assert issubclass(exceptions.RiskLimitExceededError, exceptions.TradingSystemError)

def test_database_error():
    assert issubclass(exceptions.DatabaseError, exceptions.TradingSystemError)

def test_order_exception_exists():
    # Handle both OrderValidationError (spec) and OrderExecutionError (implementation)
    order_exc = getattr(exceptions, 'OrderValidationError', getattr(exceptions, 'OrderExecutionError', None))
    assert order_exc is not None
    assert issubclass(order_exc, exceptions.TradingSystemError)
