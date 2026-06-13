"""
Mathematical and range-check utilities for Risk Guard and AI Validator.
"""
from decimal import Decimal, ROUND_HALF_UP

type Number = int | float | Decimal

def safe_divide(numerator: Number, denominator: Number, default: float = 0.0) -> float:
    """
    Safely divides two numbers, returning a default value if the denominator is zero.
    """
    if denominator == 0:
        return float(default)
    return float(numerator) / float(denominator)

def calculate_percentage_change(old_value: Number, new_value: Number) -> float:
    """
    Calculates the percentage change from old_value to new_value.
    Returns 0.0 if both are zero. Handles division by zero safely.
    """
    if old_value == 0:
        if new_value == 0:
            return 0.0
        return float('inf') if new_value > 0 else float('-inf')
    return float(new_value - old_value) / float(abs(old_value))

def calculate_drawdown(peak: Number, current: Number) -> float:
    """
    Calculates the drawdown percentage from a peak value.
    Returns a negative float representing the drawdown (e.g., -0.05 for 5% drawdown).
    Returns 0.0 if peak is zero or negative.
    """
    if peak <= 0:
        return 0.0
    return float(current - peak) / float(peak)

def check_in_range(
    value: Number, 
    min_val: Number, 
    max_val: Number, 
    inclusive: bool = True
) -> bool:
    """
    Checks if a value is within a specified range.
    """
    if inclusive:
        return min_val <= value <= max_val
    return min_val < value < max_val

def clamp(value: Number, min_val: Number, max_val: Number) -> float:
    """
    Clamps a value to be within the specified minimum and maximum bounds.
    """
    return float(max(min_val, min(value, max_val)))

def round_to_tick(price: Number, tick_size: Number) -> float:
    """
    Rounds a price to the nearest valid tick size.
    Essential for validating AI-proposed order prices.
    """
    if tick_size <= 0:
        raise ValueError("tick_size must be strictly positive")
    
    # Use Decimal for precise rounding to avoid floating point artifacts
    d_price = Decimal(str(price))
    d_tick = Decimal(str(tick_size))
    
    rounded = (d_price / d_tick).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * d_tick
    return float(rounded)
