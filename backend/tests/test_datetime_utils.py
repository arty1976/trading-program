import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo

from backend.utils.datetime_utils import (
    KST,
    now_kst,
    today_kst,
    to_kst,
    is_trading_day,
    is_market_hours,
)


def test_kst_timezone():
    assert KST == ZoneInfo("Asia/Seoul")


def test_now_kst():
    dt = now_kst()
    assert isinstance(dt, datetime)
    assert dt.tzinfo == KST


def test_today_kst():
    d = today_kst()
    assert isinstance(d, date)


def test_to_kst_naive():
    naive_dt = datetime(2023, 1, 1, 12, 0, 0)
    result = to_kst(naive_dt)
    assert result.tzinfo == KST
    assert result.year == 2023
    assert result.hour == 12


def test_to_kst_aware():
    utc = ZoneInfo("UTC")
    aware_dt = datetime(2023, 1, 1, 12, 0, 0, tzinfo=utc)
    result = to_kst(aware_dt)
    assert result.tzinfo == KST
    # UTC 12:00 is KST 21:00
    assert result.hour == 21


@pytest.mark.parametrize("test_date, expected", [
    (date(2023, 10, 2), True),  # Monday
    (date(2023, 10, 3), True),  # Tuesday
    (date(2023, 10, 4), True),  # Wednesday
    (date(2023, 10, 5), True),  # Thursday
    (date(2023, 10, 6), True),  # Friday
    (date(2023, 10, 7), False), # Saturday
    (date(2023, 10, 8), False), # Sunday
])
def test_is_trading_day(test_date, expected):
    assert is_trading_day(test_date) is expected


def test_is_trading_day_default():
    # Ensure it doesn't crash when called with no args and returns a boolean
    assert isinstance(is_trading_day(), bool)


@pytest.mark.parametrize("test_time, expected", [
    (time(8, 59), False),
    (time(9, 0), True),
    (time(12, 0), True),
    (time(15, 30), True),
    (time(15, 31), False),
])
def test_is_market_hours(test_time, expected):
    assert is_market_hours(test_time) is expected


def test_is_market_hours_default():
    assert isinstance(is_market_hours(), bool)
