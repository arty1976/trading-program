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
    
    # Convert to KST just in case a different timezone was passed
    now_kst = now.astimezone(KST)
    return market_open <= now_kst.time() <= market_close
