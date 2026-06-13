import functools
import asyncio
import logging
import time
import random
from typing import Any, Callable, TypeVar

logger = logging.getLogger(__name__)

F = TypeVar('F', bound=Callable[..., Any])

def retry(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> Callable[[F], F]:
    """
    Retry decorator with exponential backoff for synchronous functions.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            num_retries = 0
            delay = base_delay
            
            while True:
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    num_retries += 1
                    if num_retries > max_retries:
                        logger.error(f"Max retries ({max_retries}) exceeded for {func.__name__}. Last error: {e}")
                        raise
                    
                    if jitter:
                        delay = delay * (0.5 + random.random())
                    
                    logger.warning(f"Retrying {func.__name__} in {delay:.2f}s (attempt {num_retries}/{max_retries}) after error: {e}")
                    time.sleep(delay)
                    
                    delay = min(delay * exponential_base, max_delay)
        return wrapper # type: ignore
    return decorator

def async_retry(
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    exponential_base: float = 2.0,
    jitter: bool = True,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
) -> Callable[[F], F]:
    """
    Retry decorator with exponential backoff for asynchronous functions.
    """
    def decorator(func: F) -> F:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            num_retries = 0
            delay = base_delay
            
            while True:
                try:
                    return await func(*args, **kwargs)
                except exceptions as e:
                    num_retries += 1
                    if num_retries > max_retries:
                        logger.error(f"Max retries ({max_retries}) exceeded for {func.__name__}. Last error: {e}")
                        raise
                    
                    if jitter:
                        delay = delay * (0.5 + random.random())
                    
                    logger.warning(f"Retrying {func.__name__} in {delay:.2f}s (attempt {num_retries}/{max_retries}) after error: {e}")
                    await asyncio.sleep(delay)
                    
                    delay = min(delay * exponential_base, max_delay)
        return wrapper # type: ignore
    return decorator
