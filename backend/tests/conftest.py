import pytest

ENV_VARS = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL", 
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS", 
    "LOG_LEVEL", "TZ", "MAX_SECTOR_WEIGHT", "MAX_THEME_WEIGHT",
    "MAX_MONTHLY_LOSS", "MAX_LIQUIDITY_PARTICIPATION_RATE",
    "MIN_CASH_RATIO", "MAX_PORTFOLIO_DRAWDOWN", "KILL_SWITCH_ENABLED",
    "EMERGENCY_STOP_ENABLED", "RECONCILIATION_INTERVAL_SECONDS"
]

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Autouse fixture to delete all configuration environment variables before each test."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
