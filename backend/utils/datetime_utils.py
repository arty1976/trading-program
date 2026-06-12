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
    If naive, assumes it is already KST and attaches the timezone.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)

def is_trading_day(d: date | None = None) -> bool:
    """Checks if the given date is a trading day in South Korea.
    Defaults to today in KST if no date is provided.
    """
    if d is None:
        d = today_kst()
    
    # Weekend check
    if d.weekday() >= 5:
        return False
        
    # Holiday check
    try:
        import holidays
        kr_holidays = getattr(holidays, 'SouthKorea', getattr(holidays, 'KR', None))
        if kr_holidays and d in kr_holidays():
            return False
    except Exception:
        # Fallback if holidays library is not installed or fails
        pass
        
    return True

def is_market_open(dt: datetime | None = None) -> bool:
    """Checks if the KRX market is currently open.
    Defaults to current time in KST if no datetime is provided.
    """
    if dt is None:
        dt = now_kst()
    else:
        dt = to_kst(dt)
        
    if not is_trading_day(dt.date()):
        return False
        
    market_open = time(9, 0)
    market_close = time(15, 30)
    
    return market_open <= dt.time() <= market_close
