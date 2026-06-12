"""
Time and calendar utilities for K-Stock trading.
All datetimes are strictly timezone-aware (Asia/Seoul).
"""
from datetime import datetime, date, time
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

def now_kst() -> datetime:
    """Returns the current timezone-aware datetime in Asia/Seoul."""
    return datetime.now(KST)

def today_kst() -> date:
    """Returns the current date in Asia/Seoul."""
    return now_kst().date()

def to_kst(dt: datetime) -> datetime:
    """Converts a datetime to Asia/Seoul timezone. If naive, assumes it's already KST."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)

def is_trading_day(dt: date | None = None) -> bool:
    """
    Checks if the given date is a trading day.
    Note: This is a basic implementation checking weekdays. 
    A production system should integrate a proper KRX holiday calendar.
    """
    if dt is None:
        dt = today_kst()
    # Monday = 0, Sunday = 6
    return dt.weekday() < 5

def is_market_hours(dt: datetime | None = None) -> bool:
    """Checks if the current time is within KRX regular market hours (09:00 - 15:30)."""
    if dt is None:
        dt = now_kst()
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
        
    if not is_trading_day(dt.date()):
        return False
        
    market_open = time(9, 0)
    market_close = time(15, 30)
    return market_open <= dt.time() <= market_close
