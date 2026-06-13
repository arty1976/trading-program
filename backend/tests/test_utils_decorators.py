import pytest
from backend.utils.decorators import validate_types
from backend.utils.retry import retry

class TestDecorators:
    def test_validate_types_success(self):
        @validate_types
        def add(a: int, b: int) -> int:
            return a + b
            
        assert add(1, 2) == 3

    def test_validate_types_invalid_arg(self):
        @validate_types
        def add(a: int, b: int) -> int:
            return a + b
            
        with pytest.raises(TypeError, match="Validation error"):
            add("abc", 2)

    def test_validate_types_invalid_return(self):
        @validate_types
        def get_string() -> str:
            return 123
            
        with pytest.raises(TypeError, match="Validation error"):
            get_string()

class TestRetry:
    def test_retry_success(self):
        call_count = 0
        
        @retry(max_retries=3, base_delay=0.01, jitter=False)
        def succeed():
            nonlocal call_count
            call_count += 1
            return "ok"
            
        assert succeed() == "ok"
        assert call_count == 1

    def test_retry_eventual_success(self):
        call_count = 0
        
        @retry(max_retries=3, base_delay=0.01, jitter=False)
        def fail_then_succeed():
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise ValueError("not yet")
            return "ok"
            
        assert fail_then_succeed() == "ok"
        assert call_count == 3

    def test_retry_exhausted(self):
        call_count = 0
        
        @retry(max_retries=2, base_delay=0.01, jitter=False, exceptions=(ValueError,))
        def always_fail():
            nonlocal call_count
            call_count += 1
            raise ValueError("always")
            
        with pytest.raises(ValueError, match="always"):
            always_fail()
            
        assert call_count == 3
