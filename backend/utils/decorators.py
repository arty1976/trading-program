"""
Type validation decorators using Pydantic v2.
"""
import functools
import inspect
from typing import Any, Callable, TypeVar, get_type_hints
from pydantic import ValidationError, TypeAdapter

F = TypeVar('F', bound=Callable[..., Any])

def validate_types(func: F) -> F:
    """
    Decorator to validate function arguments and return type using Pydantic TypeAdapter.
    Supports both synchronous and asynchronous functions.
    """
    hints = get_type_hints(func)
    sig = inspect.signature(func)
    is_async = inspect.iscoroutinefunction(func)
    
    def _validate_args(bound: inspect.BoundArguments) -> None:
        for name, value in bound.arguments.items():
            if name in hints and name != 'return':
                try:
                    adapter = TypeAdapter(hints[name])
                    bound.arguments[name] = adapter.validate_python(value)
                except ValidationError as e:
                    raise TypeError(f"Argument '{name}' validation failed: {e}") from e

    def _validate_return(result: Any) -> Any:
        if 'return' in hints:
            try:
                adapter = TypeAdapter(hints['return'])
                return adapter.validate_python(result)
            except ValidationError as e:
                raise TypeError(f"Return value validation failed: {e}") from e
        return result

    if is_async:
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            _validate_args(bound)
            result = await func(*bound.args, **bound.kwargs)
            return _validate_return(result)
        return async_wrapper # type: ignore
    else:
        @functools.wraps(func)
        def sync_wrapper(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            _validate_args(bound)
            result = func(*bound.args, **bound.kwargs)
            return _validate_return(result)
        return sync_wrapper # type: ignore
