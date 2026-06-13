from datetime import datetime, date
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")

def now_kst() -> datetime:
    """Returns the current timezone-aware datetime in KST."""
    return datetime.now(KST)

def today_kst() -> date:
    """Returns the current date in KST."""
    return now_kst().date()

def to_kst(dt: datetime) -> datetime:
    """Converts a datetime to KST. If naive, assumes it's already KST."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)

def is_trading_day(dt: date | None = None, holidays_set: set[date] | None = None) -> bool:
    """
    Checks if the given date is a trading day.
    Excludes weekends and optionally a provided set of holiday dates.
    """
    if dt is None:
        dt = today_kst()
        
    if dt.weekday() >= 5:  # Saturday=5, Sunday=6
        return False
        
    if holidays_set and dt in holidays_set:
        return False
        
    # Attempt to use `holidays` library if available and no explicit set provided
    if holidays_set is None:
        try:
            import holidays as holidays_lib
            kr_holidays = holidays_lib.SouthKorea(years=dt.year)
            if dt in kr_holidays:
                return False
        except ImportError:
            pass
        except AttributeError:
            # Fallback if SouthKorea is not available in the installed version
            pass
            
    return True
