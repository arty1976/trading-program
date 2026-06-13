import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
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

class TestDatetimeUtils:
    def test_get_current_kst_is_timezone_aware(self):
        now = get_current_kst()
        assert now.tzinfo is not None
        assert now.tzinfo == KST

    def test_get_today_kst_returns_date(self):
        today = get_today_kst()
        assert isinstance(today, date)

    def test_is_trading_day_weekend(self):
        sat = date(2023, 10, 28)
        sun = date(2023, 10, 29)
        assert is_trading_day(sat) is False
        assert is_trading_day(sun) is False

    def test_is_trading_day_weekday(self):
        fri = date(2023, 10, 27)
        assert is_trading_day(fri) is True

    def test_is_market_open_during_hours(self):
        dt = datetime(2023, 10, 25, 10, 0, tzinfo=KST)
        assert is_market_open(dt) is True

    def test_is_market_open_before_hours(self):
        dt = datetime(2023, 10, 25, 8, 30, tzinfo=KST)
        assert is_market_open(dt) is False

    def test_is_market_open_after_hours(self):
        dt = datetime(2023, 10, 25, 16, 0, tzinfo=KST)
        assert is_market_open(dt) is False

    def test_is_market_open_weekend(self):
        dt = datetime(2023, 10, 28, 10, 0, tzinfo=KST)
        assert is_market_open(dt) is False

    def test_is_market_open_naive_datetime_raises(self):
        dt = datetime(2023, 10, 25, 10, 0)
        with pytest.raises(ValueError, match="Naive datetime"):
            is_market_open(dt)

    def test_is_pre_market(self):
        dt = datetime(2023, 10, 25, 8, 30, tzinfo=KST)
        assert is_pre_market(dt) is True
        
        dt2 = datetime(2023, 10, 25, 9, 0, tzinfo=KST)
        assert is_pre_market(dt2) is False

    def test_is_post_market(self):
        dt = datetime(2023, 10, 25, 15, 45, tzinfo=KST)
        assert is_post_market(dt) is True
        
        dt2 = datetime(2023, 10, 25, 15, 30, tzinfo=KST)
        assert is_post_market(dt2) is False

    def test_verify_timestamp_freshness_valid(self):
        now = datetime(2023, 10, 25, 10, 0, 0, tzinfo=KST)
        ts = datetime(2023, 10, 25, 9, 59, 30, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is True

    def test_verify_timestamp_freshness_expired(self):
        now = datetime(2023, 10, 25, 10, 0, 0, tzinfo=KST)
        ts = datetime(2023, 10, 25, 9, 58, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is False

    def test_verify_timestamp_freshness_future(self):
        now = datetime(2023, 10, 25, 10, 0, 0, tzinfo=KST)
        ts = datetime(2023, 10, 25, 10, 1, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is False

    def test_verify_timestamp_freshness_naive_raises(self):
        now = datetime(2023, 10, 25, 10, 0, 0, tzinfo=KST)
        ts = datetime(2023, 10, 25, 9, 59, 30)
        with pytest.raises(ValueError, match="Naive datetime"):
            verify_timestamp_freshness(ts, 60.0, now)
