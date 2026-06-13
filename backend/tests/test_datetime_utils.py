import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from unittest.mock import patch
from backend.utils.datetime_utils import (
    now_kst,
    today_kst,
    to_kst,
    is_trading_day,
    is_market_open,
    KST,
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
    assert d == now_kst().date()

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

def test_is_trading_day_weekend():
    # 2023-10-28 is a Saturday
    sat = date(2023, 10, 28)
    assert is_trading_day(sat) is False
    
    # 2023-10-29 is a Sunday
    sun = date(2023, 10, 29)
    assert is_trading_day(sun) is False

def test_is_trading_day_weekday():
    # 2023-10-27 is a Friday and not a Korean holiday
    fri = date(2023, 10, 27)
    assert is_trading_day(fri) is True

def test_is_trading_day_default():
    with patch('backend.utils.datetime_utils.today_kst') as mock_today:
        mock_today.return_value = date(2023, 10, 27) # Friday
        assert is_trading_day() is True

def test_is_market_open_weekend():
    sat = datetime(2023, 10, 28, 10, 0, 0, tzinfo=KST)
    assert is_market_open(sat) is False

def test_is_market_open_outside_hours():
    # Friday before market open
    fri_morning = datetime(2023, 10, 27, 8, 59, 0, tzinfo=KST)
    assert is_market_open(fri_morning) is False
    
    # Friday after market close
    fri_evening = datetime(2023, 10, 27, 15, 31, 0, tzinfo=KST)
    assert is_market_open(fri_evening) is False

def test_is_market_open_during_hours():
    fri_open = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
    assert is_market_open(fri_open) is True
    
    fri_close_exact = datetime(2023, 10, 27, 15, 30, 0, tzinfo=KST)
    assert is_market_open(fri_close_exact) is True

def test_is_market_open_default():
    with patch('backend.utils.datetime_utils.now_kst') as mock_now:
        mock_now.return_value = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
        assert is_market_open() is True
