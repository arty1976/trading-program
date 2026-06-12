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
    """
    Converts a datetime to Asia/Seoul timezone.
    If naive, assumes it's already KST and attaches the timezone.
    If aware, converts it to KST.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def is_trading_day(d: date | None = None) -> bool:
    """
    Basic check if a given date is a trading day (KRX).
    Excludes weekends. (Full holiday calendar would require an external lib or DB,
    but we implement a basic weekend check here as a baseline).
    """
    if d is None:
        d = today_kst()
    # 5 = Saturday, 6 = Sunday
    return d.weekday() < 5


def is_market_hours(t: time | None = None) -> bool:
    """
    Checks if the given time is within regular KRX market hours (09:00 - 15:30).
    """
    if t is None:
        t = now_kst().time()
    
    market_open = time(9, 0)
    market_close = time(15, 30)
    return market_open <= t <= market_close
