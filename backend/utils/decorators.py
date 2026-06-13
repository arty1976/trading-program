import functools
import inspect
import types
import typing
import time
import asyncio
from typing import Any, Callable, TypeVar, Union

F = TypeVar('F', bound=Callable[..., Any])

def _validate_type(name: str, value: Any, expected_type: Any):
    """Internal helper to validate a single value against an expected type."""
    origin = typing.get_origin(expected_type)
    
    # 1. Handle Union types (int | str, Union[int, str], Optional[X])
    if origin is types.UnionType or origin is typing.Union:
        args = typing.get_args(expected_type)
        if value is None and type(None) in args:
            return
            
        for arg in args:
            try:
                _validate_type(name, value, arg)
                return
            except TypeError:
                continue
                
        raise TypeError(f"Argument '{name}' expected one of {args}, got {type(value).__name__}")

    # 2. Handle generic collections (list, dict, etc.) - skip deep validation
    if origin is not None:
        if isinstance(origin, type) and not isinstance(value, origin):
            raise TypeError(f"Argument '{name}' expected {expected_type}, got {type(value).__name__}")
        return

    # 3. Handle basic types
    if isinstance(expected_type, type):
        if not isinstance(value, expected_type):
            raise TypeError(f"Argument '{name}' expected {expected_type.__name__}, got {type(value).__name__}")
    elif expected_type is typing.Any:
        return


def strict_types(func: F) -> F:
    """
    Decorator that validates function arguments against type hints at runtime.
    """
    sig = inspect.signature(func)
    hints = typing.get_type_hints(func)
    
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        
        for name, value in bound.arguments.items():
            if name in hints:
                expected_type = hints[name]
                _validate_type(name, value, expected_type)
                
        return func(*args, **kwargs)
        
    return wrapper # type: ignore


def retry(
    max_retries: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: tuple[type[Exception], ...] = (Exception,)
):
    """
    Retry decorator with exponential backoff. Supports both sync and async functions.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            _delay = delay
            last_exc = None
            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_exc = e
                    if attempt == max_retries:
                        raise
                    await asyncio.sleep(_delay)
                    _delay *= backoff
            raise last_exc # type: ignore

        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            _delay = delay
            last_exc = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exc = e
                    if attempt == max_retries:
                        raise
                    time.sleep(_delay)
                    _delay *= backoff
            raise last_exc # type: ignore

        if asyncio.iscoroutinefunction(func):
            return async_wrapper # type: ignore
        return sync_wrapper # type: ignore

    return decorator
