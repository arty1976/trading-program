from datetime import datetime, date, time
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

try:
    import holidays
    _kr_holidays = holidays.SouthKorea()
    def _is_holiday(d: date) -> bool:
        return d in _kr_holidays
except ImportError:
    def _is_holiday(d: date) -> bool:
        # Fallback if holidays package is not installed
        return False

def now_kst() -> datetime:
    """Returns the current timezone-aware datetime in Asia/Seoul."""
    return datetime.now(KST)

def today_kst() -> date:
    """Returns the current date in Asia/Seoul."""
    return now_kst().date()

def to_kst(dt: datetime) -> datetime:
    """Converts a datetime to Asia/Seoul timezone.
    If naive, assumes it's already in KST and attaches the timezone.
    If aware, converts it to KST.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)

def is_trading_day(d: date | None = None) -> bool:
    """Checks if the given date is a trading day in South Korea.
    Excludes weekends and public holidays.
    """
    if d is None:
        d = today_kst()
    if d.weekday() >= 5:  # Saturday or Sunday
        return False
    if _is_holiday(d):
        return False
    return True

def is_market_open(dt: datetime | None = None) -> bool:
    """Checks if the KRX market is currently open.
    Market hours: 09:00 to 15:30 KST on trading days.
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
