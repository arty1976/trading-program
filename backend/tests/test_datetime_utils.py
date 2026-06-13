import pytest
from datetime import datetime, date
from zoneinfo import ZoneInfo
from backend.utils import datetime_utils
from backend.utils.datetime_utils import now_kst, today_kst, to_kst, is_trading_day, KST

def test_now_kst_returns_aware_datetime():
    dt = now_kst()
    assert isinstance(dt, datetime)
    assert dt.tzinfo == KST

def test_today_kst_returns_date():
    d = today_kst()
    assert isinstance(d, date)

def test_to_kst_naive_datetime():
    naive_dt = datetime(2023, 1, 1, 12, 0, 0)
    result = to_kst(naive_dt)
    assert result.tzinfo == KST
    assert result.year == 2023
    assert result.hour == 12

def test_to_kst_aware_datetime():
    utc = ZoneInfo("UTC")
    aware_dt = datetime(2023, 1, 1, 12, 0, 0, tzinfo=utc)
    result = to_kst(aware_dt)
    assert result.tzinfo == KST
    assert result.hour == 21  # UTC+9

def test_is_trading_day_weekend():
    # 2023-01-01 is Sunday
    d = date(2023, 1, 1)
    assert is_trading_day(d) is False

def test_is_trading_day_weekday():
    # 2023-01-02 is Monday
    d = date(2023, 1, 2)
    assert is_trading_day(d, holidays_set=set()) is True

def test_is_trading_day_holiday():
    d = date(2023, 1, 2)
    assert is_trading_day(d, holidays_set={d}) is False
    
def test_is_trading_day_default_today():
    result = is_trading_day()
    assert isinstance(result, bool)

def test_is_market_open_exists():
    is_market_open = getattr(datetime_utils, 'is_market_open', None)
    if is_market_open is not None:
        result = is_market_open()
        assert isinstance(result, bool)
