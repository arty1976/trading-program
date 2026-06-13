import pytest
import asyncio
import time
from typing import Optional, Union, Any
from backend.utils.decorators import strict_types, retry

# --- strict_types tests ---

def test_strict_types_basic():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
        
    assert add(1, 2) == 3
    
    with pytest.raises(TypeError, match="Argument 'a' expected int, got str"):
        add("1", 2)

def test_strict_types_union():
    @strict_types
    def process(val: Union[int, str]):
        return val
        
    assert process(1) == 1
    assert process("a") == "a"
    
    with pytest.raises(TypeError):
        process([1, 2])

def test_strict_types_optional():
    @strict_types
    def process(val: Optional[int]):
        return val
        
    assert process(1) == 1
    assert process(None) is None
    
    with pytest.raises(TypeError):
        process("string")

def test_strict_types_any():
    @strict_types
    def process(val: Any):
        return val
        
    assert process(1) == 1
    assert process("a") == "a"
    assert process(None) is None

def test_strict_types_kwargs():
    @strict_types
    def greet(name: str, age: int = 20):
        return f"{name} is {age}"
        
    assert greet("Alice") == "Alice is 20"
    assert greet("Bob", age=30) == "Bob is 30"
    
    with pytest.raises(TypeError):
        greet("Charlie", age="thirty")


# --- retry tests ---

def test_retry_sync_success():
    call_count = 0
    
    @retry(max_retries=3, delay=0.01, backoff=2.0, exceptions=(ValueError,))
    def succeed():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("fail")
        return "success"
        
    assert succeed() == "success"
    assert call_count == 3

def test_retry_sync_exhausted():
    call_count = 0
    
    @retry(max_retries=2, delay=0.01, backoff=2.0, exceptions=(ValueError,))
    def fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("always fail")
        
    with pytest.raises(ValueError, match="always fail"):
        fail()
        
    assert call_count == 3 # 1 initial + 2 retries

def test_retry_sync_unhandled_exception():
    call_count = 0
    
    @retry(max_retries=3, delay=0.01, backoff=2.0, exceptions=(ValueError,))
    def fail_type_error():
        nonlocal call_count
        call_count += 1
        raise TypeError("wrong type")
        
    with pytest.raises(TypeError, match="wrong type"):
        fail_type_error()
        
    assert call_count == 1 # No retry for TypeError

def test_retry_async_success():
    call_count = 0
    
    @retry(max_retries=3, delay=0.01, backoff=2.0, exceptions=(ValueError,))
    async def succeed():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("fail")
        return "success"
        
    result = asyncio.run(succeed())
    assert result == "success"
    assert call_count == 3

def test_retry_async_exhausted():
    call_count = 0
    
    @retry(max_retries=2, delay=0.01, backoff=2.0, exceptions=(ValueError,))
    async def fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("always fail")
        
    with pytest.raises(ValueError, match="always fail"):
        asyncio.run(fail())
        
    assert call_count == 3

def test_retry_backoff_timing():
    call_count = 0
    
    @retry(max_retries=2, delay=0.1, backoff=2.0, exceptions=(ValueError,))
    def fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("fail")
        
    start = time.time()
    with pytest.raises(ValueError):
        fail()
    elapsed = time.time() - start
    
    # delay=0.1, backoff=2.0
    # attempt 0: fail, sleep 0.1
    # attempt 1: fail, sleep 0.2
    # attempt 2: fail, raise
    # total sleep ~ 0.3
    assert elapsed >= 0.29
