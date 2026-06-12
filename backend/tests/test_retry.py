import pytest
import asyncio
from backend.utils.retry import retry, async_retry
from backend.utils.exceptions import RetryExhausted

def test_retry_success_first_attempt():
    call_count = 0
    
    @retry(max_attempts=3, base_delay=0.01, jitter=False)
    def succeed():
        nonlocal call_count
        call_count += 1
        return "ok"
        
    assert succeed() == "ok"
    assert call_count == 1

def test_retry_success_after_retries():
    call_count = 0
    
    @retry(max_attempts=3, base_delay=0.01, jitter=False, retryable_exceptions=(ValueError,))
    def fail_then_succeed():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("fail")
        return "ok"
        
    assert fail_then_succeed() == "ok"
    assert call_count == 3

def test_retry_exhausted():
    call_count = 0
    
    @retry(max_attempts=2, base_delay=0.01, jitter=False, retryable_exceptions=(ValueError,))
    def always_fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("fail")
        
    with pytest.raises(RetryExhausted):
        always_fail()
    assert call_count == 2

def test_retry_non_retryable_exception():
    call_count = 0
    
    @retry(max_attempts=3, base_delay=0.01, jitter=False, retryable_exceptions=(ValueError,))
    def raise_type_error():
        nonlocal call_count
        call_count += 1
        raise TypeError("fail")
        
    with pytest.raises(TypeError):
        raise_type_error()
    assert call_count == 1

def test_async_retry_success():
    call_count = 0
    
    @async_retry(max_attempts=3, base_delay=0.01, jitter=False)
    async def succeed():
        nonlocal call_count
        call_count += 1
        return "ok"
        
    assert asyncio.run(succeed()) == "ok"
    assert call_count == 1

def test_async_retry_exhausted():
    call_count = 0
    
    @async_retry(max_attempts=2, base_delay=0.01, jitter=False, retryable_exceptions=(ValueError,))
    async def always_fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("fail")
        
    with pytest.raises(RetryExhausted):
        asyncio.run(always_fail())
    assert call_count == 2
