import pytest
from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from unittest.mock import patch

from backend.utils.datetime_utils import (
    KST,
    get_current_kst,
    get_today_kst,
    is_trading_day,
    is_market_open,
)

def test_kst_timezone():
    assert KST == ZoneInfo("Asia/Seoul")

def test_get_current_kst():
    now = get_current_kst()
    assert isinstance(now, datetime)
    assert now.tzinfo == KST

def test_get_today_kst():
    today = get_today_kst()
    assert isinstance(today, date)

def test_is_trading_day_weekday():
    # Wednesday
    d = date(2023, 10, 4)
    assert is_trading_day(d) is True

def test_is_trading_day_weekend():
    # Saturday
    d = date(2023, 10, 7)
    assert is_trading_day(d) is False
    # Sunday
    d = date(2023, 10, 8)
    assert is_trading_day(d) is False

def test_is_trading_day_default():
    with patch("backend.utils.datetime_utils.get_today_kst") as mock_today:
        mock_today.return_value = date(2023, 10, 4) # Wednesday
        assert is_trading_day() is True

def test_is_market_open_during_hours():
    # Wednesday 10:00 KST
    dt = datetime(2023, 10, 4, 10, 0, tzinfo=KST)
    assert is_market_open(dt) is True

def test_is_market_open_before_hours():
    # Wednesday 08:59 KST
    dt = datetime(2023, 10, 4, 8, 59, tzinfo=KST)
    assert is_market_open(dt) is False

def test_is_market_open_after_hours():
    # Wednesday 15:31 KST
    dt = datetime(2023, 10, 4, 15, 31, tzinfo=KST)
    assert is_market_open(dt) is False

def test_is_market_open_weekend():
    # Saturday 10:00 KST
    dt = datetime(2023, 10, 7, 10, 0, tzinfo=KST)
    assert is_market_open(dt) is False

def test_is_market_open_naive_datetime():
    dt = datetime(2023, 10, 4, 10, 0)
    with pytest.raises(ValueError, match="Naive datetime is not allowed"):
        is_market_open(dt)

def test_is_market_open_boundary():
    # 09:00 exactly
    dt_open = datetime(2023, 10, 4, 9, 0, tzinfo=KST)
    assert is_market_open(dt_open) is True
    
    # 15:30 exactly
    dt_close = datetime(2023, 10, 4, 15, 30, tzinfo=KST)
    assert is_market_open(dt_close) is True
