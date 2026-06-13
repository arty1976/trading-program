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

def test_now_kst():
    dt = now_kst()
    assert dt.tzinfo is not None
    assert dt.tzinfo == KST

def test_today_kst():
    d = today_kst()
    assert isinstance(d, date)
    assert d == now_kst().date()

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

def test_is_trading_day_weekend():
    # 2023-10-28 is a Saturday
    sat = date(2023, 10, 28)
    assert is_trading_day(sat) is False
    
    # 2023-10-29 is a Sunday
    sun = date(2023, 10, 29)
    assert is_trading_day(sun) is False

def test_is_trading_day_weekday():
    # 2023-10-27 is a Friday
    fri = date(2023, 10, 27)
    assert is_trading_day(fri) is True

def test_is_trading_day_holiday():
    # 2023-10-03 is National Foundation Day in South Korea
    holiday = date(2023, 10, 3)
    with patch('backend.utils.datetime_utils._is_holiday', return_value=True):
        assert is_trading_day(holiday) is False

def test_is_trading_day_default():
    with patch('backend.utils.datetime_utils.today_kst', return_value=date(2023, 10, 27)):
        assert is_trading_day() is True

def test_is_market_open_during_hours():
    # 2023-10-27 10:00 KST
    dt = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
    with patch('backend.utils.datetime_utils.is_trading_day', return_value=True):
        assert is_market_open(dt) is True

def test_is_market_open_before_hours():
    dt = datetime(2023, 10, 27, 8, 59, 0, tzinfo=KST)
    with patch('backend.utils.datetime_utils.is_trading_day', return_value=True):
        assert is_market_open(dt) is False

def test_is_market_open_after_hours():
    dt = datetime(2023, 10, 27, 15, 31, 0, tzinfo=KST)
    with patch('backend.utils.datetime_utils.is_trading_day', return_value=True):
        assert is_market_open(dt) is False

def test_is_market_open_weekend():
    dt = datetime(2023, 10, 28, 10, 0, 0, tzinfo=KST)
    with patch('backend.utils.datetime_utils.is_trading_day', return_value=False):
        assert is_market_open(dt) is False

def test_is_market_open_default():
    dt = datetime(2023, 10, 27, 10, 0, 0, tzinfo=KST)
    with patch('backend.utils.datetime_utils.now_kst', return_value=dt):
        with patch('backend.utils.datetime_utils.is_trading_day', return_value=True):
            assert is_market_open() is True
