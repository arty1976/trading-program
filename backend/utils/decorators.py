import functools
import inspect
import types
import time
import logging
from typing import Callable, Any, TypeVar, cast, get_origin, get_args

from .exceptions import TradingSystemError

logger = logging.getLogger(__name__)

F = TypeVar('F', bound=Callable[..., Any])

def strict_types(func: F) -> F:
    """
    Decorator that validates function arguments against their type hints at runtime.
    Supports Python 3.12 syntax including PEP 604 unions (X | Y).
    """
    sig = inspect.signature(func)
    
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound_args = sig.bind(*args, **kwargs)
        bound_args.apply_defaults()
        
        for name, value in bound_args.arguments.items():
            if name in sig.parameters:
                param = sig.parameters[name]
                if param.annotation is not inspect.Parameter.empty:
                    expected_type = param.annotation
                    
                    origin = get_origin(expected_type)
                    if origin is not None:
                        # Skip deep validation for generic types like list[int], dict[str, int]
                        # to avoid false positives and performance overhead.
                        continue
                        
                    if isinstance(expected_type, type):
                        if not isinstance(value, expected_type):
                            raise TypeError(
                                f"Argument '{name}' expected {expected_type.__name__}, "
                                f"got {type(value).__name__}"
                            )
                    elif isinstance(expected_type, types.UnionType):
                        # Handle PEP 604 unions (e.g., int | str | None)
                        valid_types = tuple(
                            t for t in get_args(expected_type) if isinstance(t, type)
                        )
                        if valid_types and not isinstance(value, valid_types):
                            raise TypeError(
                                f"Argument '{name}' expected one of {valid_types}, "
                                f"got {type(value).__name__}"
                            )
        return func(*args, **kwargs)
    
    return cast(F, wrapper)

def retry(
    max_retries: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: tuple[type[Exception], ...] = (Exception,)
) -> Callable[[F], F]:
    """
    Decorator that retries a function call with exponential backoff.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            _delay = delay
            last_exception: Exception | None = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt == max_retries:
                        logger.error(
                            f"Function {func.__name__} failed after {max_retries + 1} attempts. "
                            f"Last error: {e}"
                        )
                        raise
                    logger.warning(
                        f"Function {func.__name__} failed on attempt {attempt + 1}. "
                        f"Retrying in {_delay:.2f}s. Error: {e}"
                    )
                    time.sleep(_delay)
                    _delay *= backoff
            if last_exception:
                raise last_exception
            raise TradingSystemError("Retry loop exited unexpectedly")
        return cast(F, wrapper)
    return decorator
