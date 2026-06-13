import pytest
import asyncio
from unittest.mock import patch, MagicMock, AsyncMock
from backend.utils.retry import retry

def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()

def test_retry_sync_success():
    mock_func = MagicMock(side_effect=[ValueError("fail"), ValueError("fail"), "success"])
    
    @retry(max_retries=3, delay=0.01, backoff=1.0, exceptions=(ValueError,))
    def my_func():
        return mock_func()
        
    assert my_func() == "success"
    assert mock_func.call_count == 3

def test_retry_sync_exhausted():
    mock_func = MagicMock(side_effect=ValueError("always fail"))
    
    @retry(max_retries=2, delay=0.01, backoff=1.0, exceptions=(ValueError,))
    def my_func():
        return mock_func()
        
    with pytest.raises(ValueError, match="always fail"):
        my_func()
        
    assert mock_func.call_count == 3  # 1 initial + 2 retries

def test_retry_sync_wrong_exception():
    mock_func = MagicMock(side_effect=TypeError("wrong"))
    
    @retry(max_retries=3, delay=0.01, backoff=1.0, exceptions=(ValueError,))
    def my_func():
        return mock_func()
        
    with pytest.raises(TypeError, match="wrong"):
        my_func()
        
    assert mock_func.call_count == 1

@patch("backend.utils.retry.time_module.sleep")
def test_retry_sync_backoff(mock_sleep):
    mock_func = MagicMock(side_effect=[ValueError(), ValueError(), "success"])
    
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def my_func():
        return mock_func()
        
    my_func()
    
    assert mock_sleep.call_count == 2
    mock_sleep.assert_any_call(1.0)
    mock_sleep.assert_any_call(2.0)

def test_retry_async_success():
    mock_func = MagicMock(side_effect=[ValueError("fail"), "success"])
    
    @retry(max_retries=3, delay=0.01, backoff=1.0, exceptions=(ValueError,))
    async def my_func():
        return mock_func()
        
    result = run_async(my_func())
    assert result == "success"
    assert mock_func.call_count == 2

def test_retry_async_exhausted():
    mock_func = MagicMock(side_effect=ValueError("always fail"))
    
    with patch("backend.utils.retry.asyncio.sleep", new_callable=AsyncMock):
        @retry(max_retries=2, delay=0.01, backoff=1.0, exceptions=(ValueError,))
        async def my_func():
            return mock_func()
            
        with pytest.raises(ValueError, match="always fail"):
            run_async(my_func())
            
        assert mock_func.call_count == 3

def test_retry_async_backoff():
    mock_func = MagicMock(side_effect=[ValueError(), ValueError(), "success"])
    
    with patch("backend.utils.retry.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
        @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
        async def my_func():
            return mock_func()
            
        run_async(my_func())
        
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(1.0)
        mock_sleep.assert_any_call(2.0)
