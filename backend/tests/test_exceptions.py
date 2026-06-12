import pytest
from backend.utils.exceptions import (
    BaseAppError,
    ConfigError,
    DataError,
    BrokerAPIError,
    RiskLimitExceeded,
    OrderRejected,
    RetryExhausted,
)

def test_exception_hierarchy():
    assert issubclass(ConfigError, BaseAppError)
    assert issubclass(DataError, BaseAppError)
    assert issubclass(BrokerAPIError, BaseAppError)
    assert issubclass(RiskLimitExceeded, BaseAppError)
    assert issubclass(OrderRejected, BaseAppError)
    assert issubclass(RetryExhausted, BaseAppError)

def test_broker_api_error_attributes():
    err = BrokerAPIError("API failed", status_code=500, response_body="Internal Server Error")
    assert str(err) == "API failed"
    assert err.status_code == 500
    assert err.response_body == "Internal Server Error"

def test_broker_api_error_defaults():
    err = BrokerAPIError("API failed")
    assert err.status_code is None
    assert err.response_body is None
