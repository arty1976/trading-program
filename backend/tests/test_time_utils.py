import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from backend.utils.time_utils import (
    now_kst,
    today_kst,
    to_kst,
    is_trading_day,
    is_market_hours,
    KST,
)

def test_now_kst():
    dt = now_kst()
    assert isinstance(dt, datetime)
    assert dt.tzinfo == KST

def test_today_kst():
    d = today_kst()
    assert isinstance(d, date)

def test_to_kst_naive():
    naive_dt = datetime(2023, 1, 1, 12, 0, 0)
    aware_dt = to_kst(naive_dt)
    assert aware_dt.tzinfo == KST
    assert aware_dt.year == 2023

def test_to_kst_aware():
    utc = ZoneInfo("UTC")
    utc_dt = datetime(2023, 1, 1, 12, 0, 0, tzinfo=utc)
    kst_dt = to_kst(utc_dt)
    assert kst_dt.tzinfo == KST
    assert kst_dt.hour == 21  # UTC+9

def test_is_trading_day():
    assert is_trading_day(date(2023, 10, 2)) is True  # Monday
    assert is_trading_day(date(2023, 10, 6)) is True  # Friday
    assert is_trading_day(date(2023, 10, 7)) is False # Saturday
    assert is_trading_day(date(2023, 10, 8)) is False # Sunday

def test_is_market_hours():
    dt_open = datetime(2023, 10, 2, 10, 0, 0, tzinfo=KST)
    assert is_market_hours(dt_open) is True
    
    dt_before = datetime(2023, 10, 2, 8, 0, 0, tzinfo=KST)
    assert is_market_hours(dt_before) is False
    
    dt_after = datetime(2023, 10, 2, 16, 0, 0, tzinfo=KST)
    assert is_market_hours(dt_after) is False
    
    dt_weekend = datetime(2023, 10, 7, 10, 0, 0, tzinfo=KST)
    assert is_market_hours(dt_weekend) is False

    dt_naive = datetime(2023, 10, 2, 10, 0, 0)
    assert is_market_hours(dt_naive) is True
