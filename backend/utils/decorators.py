import functools
import inspect
from typing import Any, Callable, TypeVar, get_type_hints
from pydantic import ValidationError, TypeAdapter

F = TypeVar('F', bound=Callable[..., Any])

def validate_types(func: F) -> F:
    """
    Decorator that validates function arguments and return type using Pydantic TypeAdapter.
    Ensures strict type checking at runtime.
    """
    hints = get_type_hints(func)
    return_type = hints.pop('return', None)
    
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        sig = inspect.signature(func)
        bound_args = sig.bind(*args, **kwargs)
        bound_args.apply_defaults()
        
        for name, value in bound_args.arguments.items():
            if name in hints:
                try:
                    adapter = TypeAdapter(hints[name])
                    bound_args.arguments[name] = adapter.validate_python(value)
                except ValidationError as e:
                    raise TypeError(f"Validation error for argument '{name}': {e}") from e
                    
        result = func(*bound_args.args, **bound_args.kwargs)
        
        if return_type is not None and return_type is not type(None):
            try:
                adapter = TypeAdapter(return_type)
                result = adapter.validate_python(result)
            except ValidationError as e:
                raise TypeError(f"Validation error for return value: {e}") from e
                
        return result
        
    return wrapper # type: ignore
