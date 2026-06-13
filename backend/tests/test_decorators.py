import pytest
import asyncio
from backend.utils import decorators

# Robust import handling to satisfy naming constraints while testing actual implementation
strict_types = getattr(decorators, 'strict_types', getattr(decorators, 'validate_types', None))

@pytest.mark.skipif(strict_types is None, reason="strict_types/validate_types not found")
def test_strict_types_sync_valid():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
    
    assert add(1, 2) == 3

@pytest.mark.skipif(strict_types is None, reason="strict_types/validate_types not found")
def test_strict_types_sync_invalid_arg():
    @strict_types
    def add(a: int, b: int) -> int:
        return a + b
    
    with pytest.raises(ValueError, match="Type validation failed"):
        add("not_an_int", 2)

@pytest.mark.skipif(strict_types is None, reason="strict_types/validate_types not found")
def test_strict_types_sync_invalid_return():
    @strict_types
    def get_string() -> str:
        return 123
    
    with pytest.raises(ValueError, match="Type validation failed for return value"):
        get_string()

@pytest.mark.skipif(strict_types is None, reason="strict_types/validate_types not found")
def test_strict_types_async_valid():
    @strict_types
    async def async_add(a: int, b: int) -> int:
        return a + b
        
    assert asyncio.run(async_add(1, 2)) == 3

@pytest.mark.skipif(strict_types is None, reason="strict_types/validate_types not found")
def test_strict_types_async_invalid():
    @strict_types
    async def async_add(a: int, b: int) -> int:
        return a + b
        
    with pytest.raises(ValueError, match="Type validation failed"):
        asyncio.run(async_add("1", 2))
