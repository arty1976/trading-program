import pytest
import time
from unittest.mock import patch, MagicMock
from backend.utils.retry import retry

def test_retry_success_first_try():
    mock_func = MagicMock(return_value="success")
    
    @retry(max_retries=3, base_delay=1.0, exponential_base=2.0, exceptions=(Exception,), jitter=False)
    def my_func():
        return mock_func()
        
    result = my_func()
    assert result == "success"
    assert mock_func.call_count == 1

def test_retry_success_after_retries():
    mock_func = MagicMock(side_effect=[ValueError("fail"), ValueError("fail"), "success"])
    
    with patch("backend.utils.retry.time.sleep") as mock_sleep:
        @retry(max_retries=3, base_delay=1.0, exponential_base=2.0, exceptions=(ValueError,), jitter=False)
        def my_func():
            return mock_func()
            
        result = my_func()
        assert result == "success"
        assert mock_func.call_count == 3
        assert mock_sleep.call_count == 2

def test_retry_exhausted():
    mock_func = MagicMock(side_effect=ValueError("always fail"))
    
    with patch("backend.utils.retry.time.sleep") as mock_sleep:
        @retry(max_retries=2, base_delay=1.0, exponential_base=2.0, exceptions=(ValueError,), jitter=False)
        def my_func():
            return mock_func()
            
        with pytest.raises(ValueError, match="always fail"):
            my_func()
            
        # 1 initial + 2 retries = 3 calls
        assert mock_func.call_count == 3
        assert mock_sleep.call_count == 2

def test_retry_unhandled_exception():
    mock_func = MagicMock(side_effect=TypeError("wrong type"))
    
    with patch("backend.utils.retry.time.sleep") as mock_sleep:
        @retry(max_retries=3, base_delay=1.0, exponential_base=2.0, exceptions=(ValueError,), jitter=False)
        def my_func():
            return mock_func()
            
        with pytest.raises(TypeError, match="wrong type"):
            my_func()
            
        assert mock_func.call_count == 1
        mock_sleep.assert_not_called()

def test_retry_exponential_backoff():
    mock_func = MagicMock(side_effect=[ValueError(), ValueError(), "success"])
    
    with patch("backend.utils.retry.time.sleep") as mock_sleep:
        @retry(max_retries=3, base_delay=1.0, exponential_base=2.0, exceptions=(ValueError,), jitter=False)
        def my_func():
            return mock_func()
            
        my_func()
        
        # Delays should be 1.0, then 2.0
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(1.0)
        mock_sleep.assert_any_call(2.0)
