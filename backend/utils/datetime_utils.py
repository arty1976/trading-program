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
    """Converts a datetime object to Asia/Seoul timezone.
    If naive, assumes it is already in KST and attaches the timezone info.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)

def is_trading_day(d: date | None = None) -> bool:
    """Checks if the given date is a KRX trading day.
    Defaults to today in KST if no date is provided.
    """
    if d is None:
        d = today_kst()
        
    # Weekends are not trading days
    if d.weekday() >= 5:
        return False
        
    # Check holidays if the 'holidays' library is available
    try:
        import holidays
        kr_holidays = holidays.country_holidays("KR")
        if d in kr_holidays:
            return False
    except ImportError:
        # Fallback: basic check or assume trading day if not weekend
        pass
        
    return True

def is_market_open(dt: datetime | None = None) -> bool:
    """Checks if the KRX market is currently open.
    Market hours: 09:00 ~ 15:30 KST on trading days.
    """
    if dt is None:
        dt = now_kst()
    else:
        dt = to_kst(dt)
        
    if not is_trading_day(dt.date()):
        return False
        
    t = dt.time()
    market_open = time(9, 0)
    market_close = time(15, 30)
    
    return market_open <= t <= market_close
