import pytest
import time
from unittest.mock import patch, MagicMock
from typing import Union

from backend.utils.decorators import strict_types, retry

def test_strict_types_success():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
        
    assert add(1, 2) == 3

def test_strict_types_arg_fail():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
        
    with pytest.raises(TypeError, match="Argument 'a' expected"):
        add("1", 2)

def test_strict_types_return_fail():
    @strict_types
    def add(a: int, b: int) -> int:
        return str(a + b)
        
    with pytest.raises(TypeError, match="Return value expected"):
        add(1, 2)

def test_strict_types_union():
    @strict_types
    def process(val: Union[int, str]) -> str:
        return str(val)
        
    assert process(1) == "1"
    assert process("a") == "a"
    
    with pytest.raises(TypeError):
        process([1, 2])

def test_strict_types_python310_union():
    @strict_types
    def process(val: int | str) -> str:
        return str(val)
        
    assert process(1) == "1"
    assert process("a") == "a"

@patch('backend.utils.decorators.time.sleep', return_value=None)
def test_retry_success_first_try(mock_sleep):
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def succeed():
        return "ok"
        
    assert succeed() == "ok"
    mock_sleep.assert_not_called()

@patch('backend.utils.decorators.time.sleep', return_value=None)
def test_retry_success_after_retries(mock_sleep):
    attempts = {'count': 0}
    
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def fail_then_succeed():
        attempts['count'] += 1
        if attempts['count'] < 3:
            raise ValueError("fail")
        return "ok"
        
    assert fail_then_succeed() == "ok"
    assert attempts['count'] == 3
    assert mock_sleep.call_count == 2
    mock_sleep.assert_any_call(1.0)
    mock_sleep.assert_any_call(2.0)

@patch('backend.utils.decorators.time.sleep', return_value=None)
def test_retry_max_retries_exceeded(mock_sleep):
    @retry(max_retries=2, delay=0.1, backoff=2.0, exceptions=(ValueError,))
    def always_fail():
        raise ValueError("always fails")
        
    with pytest.raises(ValueError, match="always fails"):
        always_fail()
        
    assert mock_sleep.call_count == 2

@patch('backend.utils.decorators.time.sleep', return_value=None)
def test_retry_unhandled_exception(mock_sleep):
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def raise_type_error():
        raise TypeError("wrong type")
        
    with pytest.raises(TypeError, match="wrong type"):
        raise_type_error()
        
    mock_sleep.assert_not_called()
