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
    def test_kst_timezone(self):
        assert KST == ZoneInfo("Asia/Seoul")

    def test_get_current_kst(self):
        now = get_current_kst()
        assert now.tzinfo == KST

    def test_get_today_kst(self):
        today = get_today_kst()
        assert isinstance(today, date)

    def test_is_trading_day_weekday(self):
        assert is_trading_day(date(2024, 5, 6)) is True  # Monday
        assert is_trading_day(date(2024, 5, 10)) is True # Friday

    def test_is_trading_day_weekend(self):
        assert is_trading_day(date(2024, 5, 11)) is False # Saturday
        assert is_trading_day(date(2024, 5, 12)) is False # Sunday

    def test_is_market_open_valid(self):
        dt = datetime(2024, 5, 8, 10, 0, tzinfo=KST)
        assert is_market_open(dt) is True

    def test_is_market_open_closed_weekend(self):
        dt = datetime(2024, 5, 11, 10, 0, tzinfo=KST)
        assert is_market_open(dt) is False

    def test_is_market_open_closed_time(self):
        dt = datetime(2024, 5, 8, 16, 0, tzinfo=KST)
        assert is_market_open(dt) is False
        
    def test_is_market_open_boundary(self):
        assert is_market_open(datetime(2024, 5, 8, 9, 0, tzinfo=KST)) is True
        assert is_market_open(datetime(2024, 5, 8, 15, 30, tzinfo=KST)) is True
        assert is_market_open(datetime(2024, 5, 8, 8, 59, tzinfo=KST)) is False
        assert is_market_open(datetime(2024, 5, 8, 15, 31, tzinfo=KST)) is False

    def test_is_market_open_naive_datetime(self):
        dt = datetime(2024, 5, 8, 10, 0)
        with pytest.raises(ValueError, match="Naive datetime"):
            is_market_open(dt)

    def test_is_pre_market(self):
        assert is_pre_market(datetime(2024, 5, 8, 8, 30, tzinfo=KST)) is True
        assert is_pre_market(datetime(2024, 5, 8, 9, 0, tzinfo=KST)) is False
        assert is_pre_market(datetime(2024, 5, 8, 7, 59, tzinfo=KST)) is False

    def test_is_post_market(self):
        assert is_post_market(datetime(2024, 5, 8, 15, 45, tzinfo=KST)) is True
        assert is_post_market(datetime(2024, 5, 8, 15, 30, tzinfo=KST)) is False
        assert is_post_market(datetime(2024, 5, 8, 16, 1, tzinfo=KST)) is False

    def test_verify_timestamp_freshness_valid(self):
        now = datetime(2024, 5, 8, 10, 0, 0, tzinfo=KST)
        ts = datetime(2024, 5, 8, 9, 59, 30, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is True

    def test_verify_timestamp_freshness_stale(self):
        now = datetime(2024, 5, 8, 10, 0, 0, tzinfo=KST)
        ts = datetime(2024, 5, 8, 9, 58, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is False

    def test_verify_timestamp_freshness_future(self):
        now = datetime(2024, 5, 8, 10, 0, 0, tzinfo=KST)
        ts = datetime(2024, 5, 8, 10, 1, 0, tzinfo=KST)
        assert verify_timestamp_freshness(ts, 60.0, now) is False

    def test_verify_timestamp_freshness_naive(self):
        now = datetime(2024, 5, 8, 10, 0, 0, tzinfo=KST)
        ts = datetime(2024, 5, 8, 9, 59, 30)
        with pytest.raises(ValueError, match="Naive datetime"):
            verify_timestamp_freshness(ts, 60.0, now)
