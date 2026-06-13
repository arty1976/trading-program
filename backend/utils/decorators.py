import functools
import inspect
import asyncio
from typing import Any, Callable, TypeVar, get_type_hints
from pydantic import ValidationError, TypeAdapter

F = TypeVar("F", bound=Callable[..., Any])

def validate_types(func: F) -> F:
    """
    Decorator that validates function arguments and return values 
    using Pydantic's TypeAdapter based on type hints.
    Supports both synchronous and asynchronous functions.
    """
    hints = get_type_hints(func)
    sig = inspect.signature(func)
    
    if asyncio.iscoroutinefunction(func):
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            
            for name, value in bound.arguments.items():
                if name in hints and name != "return":
                    try:
                        adapter = TypeAdapter(hints[name])
                        bound.arguments[name] = adapter.validate_python(value)
                    except ValidationError as e:
                        raise ValueError(f"Type validation failed for argument '{name}': {e}") from e
                        
            result = await func(*bound.args, **bound.kwargs)
            
            if "return" in hints:
                try:
                    adapter = TypeAdapter(hints["return"])
                    result = adapter.validate_python(result)
                except ValidationError as e:
                    raise ValueError(f"Type validation failed for return value: {e}") from e
                    
            return result
        return async_wrapper  # type: ignore
    else:
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            
            for name, value in bound.arguments.items():
                if name in hints and name != "return":
                    try:
                        adapter = TypeAdapter(hints[name])
                        bound.arguments[name] = adapter.validate_python(value)
                    except ValidationError as e:
                        raise ValueError(f"Type validation failed for argument '{name}': {e}") from e
                        
            result = func(*bound.args, **bound.kwargs)
            
            if "return" in hints:
                try:
                    adapter = TypeAdapter(hints["return"])
                    result = adapter.validate_python(result)
                except ValidationError as e:
                    raise ValueError(f"Type validation failed for return value: {e}") from e
                    
            return result
        return sync_wrapper  # type: ignore
