import pytest
import time
from backend.utils.decorators import strict_types, retry

def test_strict_types_basic():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
        
    assert add(1, 2) == 3
    
    with pytest.raises(TypeError, match="Argument 'a' expected int"):
        add("1", 2)
        
    with pytest.raises(TypeError, match="Argument 'b' expected int"):
        add(1, "2")

def test_strict_types_pep604_union():
    @strict_types
    def process(val: int | str):
        return val
        
    assert process(1) == 1
    assert process("a") == "a"
    
    with pytest.raises(TypeError, match="Argument 'val' expected one of"):
        process([1, 2])

def test_strict_types_generic_skip():
    @strict_types
    def process_list(items: list[int]):
        return items
        
    assert process_list([1, 2, "3"]) == [1, 2, "3"]
    assert process_list("string") == "string"

def test_retry_success():
    call_count = 0
    
    @retry(max_retries=3, delay=0.01)
    def succeed():
        nonlocal call_count
        call_count += 1
        return "ok"
        
    assert succeed() == "ok"
    assert call_count == 1

def test_retry_eventual_success():
    call_count = 0
    
    @retry(max_retries=3, delay=0.01, exceptions=(ValueError,))
    def fail_then_succeed():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("fail")
        return "ok"
        
    assert fail_then_succeed() == "ok"
    assert call_count == 3

def test_retry_max_retries_exceeded():
    call_count = 0
    
    @retry(max_retries=2, delay=0.01, exceptions=(ValueError,))
    def always_fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("always fail")
        
    with pytest.raises(ValueError, match="always fail"):
        always_fail()
        
    assert call_count == 3

def test_retry_unhandled_exception():
    @retry(max_retries=3, delay=0.01, exceptions=(ValueError,))
    def raise_type_error():
        raise TypeError("wrong type")
        
    with pytest.raises(TypeError, match="wrong type"):
        raise_type_error()

def test_retry_exponential_backoff():
    call_times = []
    
    @retry(max_retries=3, delay=0.1, backoff=2.0, exceptions=(ValueError,))
    def fail():
        call_times.append(time.time())
        raise ValueError("fail")
        
    with pytest.raises(ValueError):
        fail()
        
    assert len(call_times) == 4
    delay1 = call_times[1] - call_times[0]
    delay2 = call_times[2] - call_times[1]
    delay3 = call_times[3] - call_times[2]
    
    assert 0.09 <= delay1 <= 0.15
    assert 0.18 <= delay2 <= 0.25
    assert 0.35 <= delay3 <= 0.45
