import pytest
from decimal import Decimal

from backend.utils.math_utils import (
    safe_divide,
    calculate_percentage_change,
    check_in_range,
    clamp,
    round_to_tick,
)

class TestMathUtils:
    def test_safe_divide_normal(self):
        assert safe_divide(10, 2) == 5.0
        assert safe_divide(10.0, 4.0) == 2.5
        assert safe_divide(Decimal('10'), Decimal('2')) == 5.0

    def test_safe_divide_zero_denominator(self):
        assert safe_divide(10, 0) == 0.0
        assert safe_divide(10, 0, default=-1.0) == -1.0

    def test_calculate_percentage_change_normal(self):
        assert calculate_percentage_change(100, 110) == 0.1
        assert calculate_percentage_change(100, 90) == -0.1
        assert calculate_percentage_change(50, 100) == 1.0

    def test_calculate_percentage_change_zero_old(self):
        assert calculate_percentage_change(0, 0) == 0.0
        assert calculate_percentage_change(0, 10) == float('inf')
        assert calculate_percentage_change(0, -10) == float('-inf')

    def test_check_in_range_inclusive(self):
        assert check_in_range(5, 0, 10) is True
        assert check_in_range(0, 0, 10) is True
        assert check_in_range(10, 0, 10) is True
        assert check_in_range(11, 0, 10) is False
        assert check_in_range(-1, 0, 10) is False

    def test_check_in_range_exclusive(self):
        assert check_in_range(5, 0, 10, inclusive=False) is True
        assert check_in_range(0, 0, 10, inclusive=False) is False
        assert check_in_range(10, 0, 10, inclusive=False) is False

    def test_clamp(self):
        assert clamp(5, 0, 10) == 5.0
        assert clamp(-5, 0, 10) == 0.0
        assert clamp(15, 0, 10) == 10.0
        assert clamp(0, 0, 10) == 0.0
        assert clamp(10, 0, 10) == 10.0

    def test_round_to_tick_normal(self):
        assert round_to_tick(10.3, 0.5) == 10.5
        assert round_to_tick(10.2, 0.5) == 10.0
        assert round_to_tick(1005, 10) == 1010.0
        assert round_to_tick(1004, 10) == 1000.0

    def test_round_to_tick_invalid_tick(self):
        with pytest.raises(ValueError, match="tick_size must be strictly positive"):
            round_to_tick(10.0, 0)
        with pytest.raises(ValueError, match="tick_size must be strictly positive"):
            round_to_tick(10.0, -1)
