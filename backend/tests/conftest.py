import pytest

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Isolate tests from environment variables and .env files."""
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT", 
        "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS", "LOG_LEVEL", "TZ",
        "KIS_ACCOUNT_PASSWORD"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)
