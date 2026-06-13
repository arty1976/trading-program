import functools
import asyncio
import time
import logging
from typing import Any, Callable, TypeVar, Sequence

F = TypeVar("F", bound=Callable[..., Any])
logger = logging.getLogger(__name__)

def retry_sync(
    max_retries: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: Sequence[type[Exception]] = (Exception,),
) -> Callable[[F], F]:
    """
    Synchronous retry decorator with exponential backoff.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            _delay = delay
            last_exception = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt == max_retries:
                        logger.error(f"Max retries ({max_retries}) reached for {func.__name__}.")
                        raise
                    logger.warning(
                        f"Attempt {attempt + 1}/{max_retries + 1} for {func.__name__} failed: {e}. "
                        f"Retrying in {_delay:.2f}s..."
                    )
                    time.sleep(_delay)
                    _delay *= backoff
            if last_exception:
                raise last_exception
            raise RuntimeError("Retry loop exited unexpectedly")
        return wrapper # type: ignore
    return decorator

def retry_async(
    max_retries: int = 3,
    delay: float = 1.0,
    backoff: float = 2.0,
    exceptions: Sequence[type[Exception]] = (Exception,),
) -> Callable[[F], F]:
    """
    Asynchronous retry decorator with exponential backoff.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            _delay = delay
            last_exception = None
            for attempt in range(max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt == max_retries:
                        logger.error(f"Max retries ({max_retries}) reached for {func.__name__}.")
                        raise
                    logger.warning(
                        f"Attempt {attempt + 1}/{max_retries + 1} for {func.__name__} failed: {e}. "
                        f"Retrying in {_delay:.2f}s..."
                    )
                    await asyncio.sleep(_delay)
                    _delay *= backoff
            if last_exception:
                raise last_exception
            raise RuntimeError("Retry loop exited unexpectedly")
        return wrapper # type: ignore
    return decorator
