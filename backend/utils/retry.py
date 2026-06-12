"""
Retry logic with exponential backoff for sync and async functions.
"""
import asyncio
import functools
import logging
import random
import time
from typing import Any, Callable, TypeVar, Sequence
from .exceptions import RetryExhausted

logger = logging.getLogger(__name__)

F = TypeVar('F', bound=Callable[..., Any])

def retry(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    retryable_exceptions: Sequence[type[Exception]] = (Exception,),
) -> Callable[[F], F]:
    """Synchronous retry decorator with exponential backoff."""
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            num_attempts = 0
            delay = base_delay
            
            while True:
                try:
                    return func(*args, **kwargs)
                except retryable_exceptions as e:
                    num_attempts += 1
                    if num_attempts >= max_attempts:
                        logger.error(f"Retry exhausted for {func.__name__} after {num_attempts} attempts. Last error: {e}")
                        raise RetryExhausted(f"Retry exhausted for {func.__name__}") from e
                    
                    current_delay = delay * (0.5 + random.random()) if jitter else delay
                    logger.warning(f"Attempt {num_attempts} failed for {func.__name__}: {e}. Retrying in {current_delay:.2f}s...")
                    time.sleep(current_delay)
                    
                    delay = min(delay * exponential_base, max_delay)
        return wrapper # type: ignore
    return decorator

def async_retry(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    retryable_exceptions: Sequence[type[Exception]] = (Exception,),
) -> Callable[[F], F]:
    """Asynchronous retry decorator with exponential backoff."""
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            num_attempts = 0
            delay = base_delay
            
            while True:
                try:
                    return await func(*args, **kwargs)
                except retryable_exceptions as e:
                    num_attempts += 1
                    if num_attempts >= max_attempts:
                        logger.error(f"Retry exhausted for {func.__name__} after {num_attempts} attempts. Last error: {e}")
                        raise RetryExhausted(f"Retry exhausted for {func.__name__}") from e
                    
                    current_delay = delay * (0.5 + random.random()) if jitter else delay
                    logger.warning(f"Attempt {num_attempts} failed for {func.__name__}: {e}. Retrying in {current_delay:.2f}s...")
                    await asyncio.sleep(current_delay)
                    
                    delay = min(delay * exponential_base, max_delay)
        return wrapper # type: ignore
    return decorator
