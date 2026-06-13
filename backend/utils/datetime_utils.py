"""
Timezone-aware datetime utilities for Asia/Seoul (KST).
Provides time verification helpers for trading sessions and data freshness.
"""
from datetime import datetime, date, time
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

def get_current_kst() -> datetime:
    """Returns the current timezone-aware datetime in Asia/Seoul."""
    return datetime.now(KST)

def get_today_kst() -> date:
    """Returns the current date in Asia/Seoul."""
    return get_current_kst().date()

def is_trading_day(dt: date | None = None) -> bool:
    """
    Checks if the given date is a trading day.
    Currently checks for weekends. Public holidays should be integrated via DB or API later.
    """
    if dt is None:
        dt = get_today_kst()
    # 5 = Saturday, 6 = Sunday
    if dt.weekday() >= 5:
        return False
    return True

def is_market_open(now: datetime | None = None) -> bool:
    """
    Checks if the KRX market is currently open.
    Standard hours: 09:00 - 15:30 KST.
    """
    if now is None:
        now = get_current_kst()
        
    if now.tzinfo is None:
        raise ValueError("Naive datetime is not allowed. Provide a timezone-aware datetime.")
        
    if not is_trading_day(now.date()):
        return False
        
    market_open = time(9, 0)
    market_close = time(15, 30)
    
    now_kst = now.astimezone(KST)
    return market_open <= now_kst.time() <= market_close

def is_pre_market(now: datetime | None = None) -> bool:
    """
    Checks if the current time is in the pre-market session (08:00 - 09:00 KST).
    """
    if now is None:
        now = get_current_kst()
    if now.tzinfo is None:
        raise ValueError("Naive datetime is not allowed. Provide a timezone-aware datetime.")
    if not is_trading_day(now.date()):
        return False
        
    now_kst = now.astimezone(KST)
    return time(8, 0) <= now_kst.time() < time(9, 0)

def is_post_market(now: datetime | None = None) -> bool:
    """
    Checks if the current time is in the post-market session (15:30 - 16:00 KST).
    """
    if now is None:
        now = get_current_kst()
    if now.tzinfo is None:
        raise ValueError("Naive datetime is not allowed. Provide a timezone-aware datetime.")
    if not is_trading_day(now.date()):
        return False
        
    now_kst = now.astimezone(KST)
    return time(15, 30) < now_kst.time() <= time(16, 0)

def verify_timestamp_freshness(
    timestamp: datetime, 
    max_delay_seconds: float, 
    now: datetime | None = None
) -> bool:
    """
    Verifies if a given timestamp is fresh (within max_delay_seconds from now).
    Used by Risk Guard and AI Validator to ensure data is not stale.
    """
    if timestamp.tzinfo is None:
        raise ValueError("Naive datetime is not allowed for timestamp.")
    if now is None:
        now = get_current_kst()
    if now.tzinfo is None:
        raise ValueError("Naive datetime is not allowed for now.")
        
    delta = (now - timestamp).total_seconds()
    return 0 <= delta <= max_delay_seconds
