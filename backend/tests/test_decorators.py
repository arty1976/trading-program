import pytest
import asyncio
from backend.utils.decorators import validate_types

def test_validate_types_sync_success():
    @validate_types
    def add(a: int, b: int) -> int:
        return a + b
    
    assert add(1, 2) == 3

def test_validate_types_sync_coercion():
    @validate_types
    def add(a: int, b: int) -> int:
        return a + b
    
    assert add("1", "2") == 3

def test_validate_types_sync_failure():
    @validate_types
    def add(a: int, b: int) -> int:
        return a + b
    
    with pytest.raises(TypeError, match="Argument 'a' validation failed"):
        add("not_an_int", 2)

def test_validate_types_return_failure():
    @validate_types
    def get_int() -> int:
        return "not_an_int"
        
    with pytest.raises(TypeError, match="Return value validation failed"):
        get_int()

def test_validate_types_async_success():
    @validate_types
    async def async_add(a: int, b: int) -> int:
        return a + b
        
    assert asyncio.run(async_add(1, 2)) == 3

def test_validate_types_async_failure():
    @validate_types
    async def async_add(a: int, b: int) -> int:
        return a + b
        
    with pytest.raises(TypeError, match="Argument 'a' validation failed"):
        asyncio.run(async_add("not_an_int", 2))
