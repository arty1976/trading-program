import functools
import inspect
import time
import logging
import types
import typing
from typing import get_type_hints, get_origin, get_args, Any, Callable

logger = logging.getLogger(__name__)

def _check_type(value: Any, expected_type: Any) -> bool:
    if expected_type is Any:
        return True
        
    origin = get_origin(expected_type)
    args = get_args(expected_type)
    
    # Handle Union types (e.g., int | str, Union[int, str])
    if origin is types.UnionType or origin is typing.Union:
        return any(_check_type(value, arg) for arg in args)
        
    # For actual generic collections like list, dict, etc., skip deep validation
    if origin is not None:
        try:
            return isinstance(value, origin)
        except TypeError:
            return True
        
    # Basic type check
    try:
        return isinstance(value, expected_type)
    except TypeError:
        return True

def strict_types(func: Callable) -> Callable:
    """
    Decorator that validates the types of arguments and return values at runtime.
    Supports Union types (e.g., int | str, Union[int, str]).
    """
    hints = get_type_hints(func)
    
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        sig = inspect.signature(func)
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        
        for name, value in bound.arguments.items():
            if name in hints:
                expected_type = hints[name]
                if not _check_type(value, expected_type):
                    raise TypeError(
                        f"Argument '{name}' expected {expected_type}, got {type(value).__name__}"
                    )
                    
        result = func(*args, **kwargs)
        
        if 'return' in hints:
            expected_return = hints['return']
            if not _check_type(result, expected_return):
                raise TypeError(
                    f"Return value expected {expected_return}, got {type(result).__name__}"
                )
                
        return result
    return wrapper

def retry(
    max_retries: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: tuple[type[Exception], ...] = (Exception,)
):
    """
    Decorator that retries a function with exponential backoff.
    """
    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            current_delay = delay
            last_exception = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt == max_retries:
                        logger.error(f"Function {func.__name__} failed after {max_retries + 1} attempts: {e}")
                        raise
                    logger.warning(
                        f"Function {func.__name__} failed (attempt {attempt + 1}/{max_retries + 1}): {e}. "
                        f"Retrying in {current_delay:.2f}s..."
                    )
                    time.sleep(current_delay)
                    current_delay *= backoff
            if last_exception:
                raise last_exception
        return wrapper
    return decorator
