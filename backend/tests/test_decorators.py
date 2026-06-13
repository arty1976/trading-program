import pytest
from backend.utils.decorators import validate_types

def test_validate_types_success():
    @validate_types
    def add(a: int, b: int) -> int:
        return a + b
        
    assert add(1, 2) == 3

def test_validate_types_arg_error():
    @validate_types
    def add(a: int, b: int) -> int:
        return a + b
        
    with pytest.raises(TypeError, match="Validation error for argument"):
        add(1, "two")

def test_validate_types_return_error():
    @validate_types
    def bad_return(a: int) -> int:
        return "not an int" # type: ignore
        
    with pytest.raises(TypeError, match="Validation error for return value"):
        bad_return(1)

def test_validate_types_no_hints():
    @validate_types
    def no_hints(a, b):
        return a + b
        
    assert no_hints(1, 2) == 3
