import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from unittest.mock import patch
import backend.utils.datetime_utils as dt_utils

KST = ZoneInfo("Asia/Seoul")

def test_now_kst():
    now = dt_utils.now_kst()
    assert isinstance(now, datetime)
    assert now.tzinfo == KST

def test_today_kst():
    today = dt_utils.today_kst()
    assert isinstance(today, date)

def test_to_kst_naive():
    naive_dt = datetime(2023, 1, 1, 12, 0, 0)
    result = dt_utils.to_kst(naive_dt)
    assert result.tzinfo == KST
    assert result.year == 2023
    assert result.hour == 12

def test_to_kst_aware():
    utc = ZoneInfo("UTC")
    aware_dt = datetime(2023, 1, 1, 12, 0, 0, tzinfo=utc)
    result = dt_utils.to_kst(aware_dt)
    assert result.tzinfo == KST
    assert result.hour == 21 # UTC+9

def test_is_trading_day_weekend():
    sat = date(2023, 10, 28)
    assert dt_utils.is_trading_day(sat) is False
    
    sun = date(2023, 10, 29)
    assert dt_utils.is_trading_day(sun) is False

def test_is_trading_day_weekday():
    fri = date(2023, 10, 27)
    assert dt_utils.is_trading_day(fri) is True

def test_is_trading_day_default():
    with patch('backend.utils.datetime_utils.today_kst') as mock_today:
        mock_today.return_value = date(2023, 10, 27)
        assert dt_utils.is_trading_day() is True

def test_is_market_open_weekend():
    sat_dt = datetime(2023, 10, 28, 10, 0, 0, tzinfo=KST)
    assert dt_utils.is_market_open(sat_dt) is False

def test_is_market_open_time():
    before = datetime(2023, 10, 27, 8, 59, 0, tzinfo=KST)
    assert dt_utils.is_market_open(before) is False
    
    during = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
    assert dt_utils.is_market_open(during) is True
    
    after = datetime(2023, 10, 27, 15, 31, 0, tzinfo=KST)
    assert dt_utils.is_market_open(after) is False
    
    assert dt_utils.is_market_open(datetime(2023, 10, 27, 9, 0, 0, tzinfo=KST)) is True
    assert dt_utils.is_market_open(datetime(2023, 10, 27, 15, 30, 0, tzinfo=KST)) is True

def test_is_market_open_default():
    with patch('backend.utils.datetime_utils.now_kst') as mock_now:
        mock_now.return_value = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
        assert dt_utils.is_market_open() is True
