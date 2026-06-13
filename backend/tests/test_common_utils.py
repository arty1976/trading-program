import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from decimal import Decimal

from backend.utils.datetime_utils import (
    KST,
    get_current_kst,
    get_today_kst,
    is_trading_day,
    is_market_open,
    is_pre_market,
    is_post_market,
    verify_timestamp_freshness,
)
from backend.utils.math_utils import (
    safe_divide,
    calculate_percentage_change,
    calculate_drawdown,
    check_in_range,
    clamp,
    round_to_tick,
)
from backend.utils.exceptions import (
    TradingSystemError,
    ConfigurationError,
    DataQualityError,
    APIConnectionError,
    OrderExecutionError,
    RiskLimitExceededError,
    AuthenticationError,
)


class TestDatetimeUtils:
    def test_get_current_kst(self):
        now = get_current_kst()
        assert now.tzinfo == KST

    def test_get_today_kst(self):
        today = get_today_kst()
        assert isinstance(today, date)

    def test_is_trading_day_weekend(self):
        # Saturday
        sat = date(2024, 5, 4)
        assert is_trading_day(sat) is False
        # Sunday
        sun = date(2024, 5, 5)
        assert is_trading_day(sun) is False
        # Monday
        mon = date(2024, 5, 6)
        assert is_trading_day(mon) is True

    def test_is_market_open(self):
        # Monday 10:00 KST
        dt_open = datetime(2024, 5, 6, 10, 0, tzinfo=KST)
        assert is_market_open(dt_open) is True
        
        # Monday 08:00 KST
        dt_closed = datetime(2024, 5, 6, 8, 0, tzinfo=KST)
        assert is_market_open(dt_closed) is False
        
        # Saturday 10:00 KST
        dt_weekend = datetime(2024, 5, 4, 10, 0, tzinfo=KST)
        assert is_market_open(dt_weekend) is False

    def test_is_market_open_naive_dt(self):
        with pytest.raises(ValueError, match="Naive datetime"):
            is_market_open(datetime(2024, 5, 6, 10, 0))

    def test_is_pre_market(self):
        dt_pre = datetime(2024, 5, 6, 8, 30, tzinfo=KST)
        assert is_pre_market(dt_pre) is True
        
        dt_open = datetime(2024, 5, 6, 9, 30, tzinfo=KST)
        assert is_pre_market(dt_open) is False

    def test_is_post_market(self):
        dt_post = datetime(2024, 5, 6, 15, 45, tzinfo=KST)
        assert is_post_market(dt_post) is True
        
        dt_open = datetime(2024, 5, 6, 14, 0, tzinfo=KST)
        assert is_post_market(dt_open) is False

    def test_verify_timestamp_freshness(self):
        now = datetime(2024, 5, 6, 10, 0, 0, tzinfo=KST)
        ts_fresh = datetime(2024, 5, 6, 9, 59, 30, tzinfo=KST)
        assert verify_timestamp_freshness(ts_fresh, 60.0, now) is True
        
        ts_stale = datetime(2024, 5, 6, 9, 58, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts_stale, 60.0, now) is False
        
        ts_future = datetime(2024, 5, 6, 10, 1, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts_future, 60.0, now) is False

    def test_verify_timestamp_freshness_naive(self):
        with pytest.raises(ValueError, match="Naive datetime"):
            verify_timestamp_freshness(datetime(2024, 5, 6, 10, 0), 60.0)


class TestMathUtils:
    def test_safe_divide(self):
        assert safe_divide(10, 2) == 5.0
        assert safe_divide(10, 0) == 0.0
        assert safe_divide(10, 0, default=-1.0) == -1.0
        assert safe_divide(Decimal('10'), Decimal('2')) == 5.0

    def test_calculate_percentage_change(self):
        assert calculate_percentage_change(100, 110) == 0.1
        assert calculate_percentage_change(100, 90) == -0.1
        assert calculate_percentage_change(0, 0) == 0.0
        assert calculate_percentage_change(0, 10) == float('inf')
        assert calculate_percentage_change(0, -10) == float('-inf')

    def test_calculate_drawdown(self):
        assert calculate_drawdown(100, 90) == -0.1
        assert calculate_drawdown(100, 100) == 0.0
        assert calculate_drawdown(0, 50) == 0.0
        assert calculate_drawdown(-10, 5) == 0.0

    def test_check_in_range(self):
        assert check_in_range(5, 0, 10) is True
        assert check_in_range(0, 0, 10, inclusive=True) is True
        assert check_in_range(0, 0, 10, inclusive=False) is False
        assert check_in_range(11, 0, 10) is False

    def test_clamp(self):
        assert clamp(5, 0, 10) == 5.0
        assert clamp(-5, 0, 10) == 0.0
        assert clamp(15, 0, 10) == 10.0

    def test_round_to_tick(self):
        assert round_to_tick(10.3, 0.5) == 10.5
        assert round_to_tick(10.2, 0.5) == 10.0
        assert round_to_tick(10050, 100) == 10100.0
        with pytest.raises(ValueError, match="strictly positive"):
            round_to_tick(10.0, 0)


class TestExceptions:
    def test_exceptions_hierarchy(self):
        assert issubclass(ConfigurationError, TradingSystemError)
        assert issubclass(DataQualityError, TradingSystemError)
        assert issubclass(APIConnectionError, TradingSystemError)
        assert issubclass(OrderExecutionError, TradingSystemError)
        assert issubclass(RiskLimitExceededError, TradingSystemError)
        assert issubclass(AuthenticationError, TradingSystemError)
