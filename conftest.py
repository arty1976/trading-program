import os
import pytest
from backend.config import Settings

def pytest_addoption(parser):
    parser.addoption(
        "--require-postgres",
        action="store_true",
        default=False,
        help="Fail if PostgreSQL integration tests are skipped",
    )

def pytest_configure(config):
    config.addinivalue_line(
        "markers", "postgres_integration: Mark tests that require PostgreSQL"
    )

def pytest_runtest_setup(item):
    if "postgres_integration" in item.keywords:
        db_url = os.environ.get("P2_TEST_POSTGRES_URL")
        require_postgres = item.config.getoption("--require-postgres")
        if not db_url:
            if require_postgres:
                pytest.fail(
                    "PostgreSQL integration tests are required (--require-postgres is set), "
                    "but P2_TEST_POSTGRES_URL environment variable is missing."
                )
            else:
                pytest.skip(
                    "P2_TEST_POSTGRES_URL environment variable is missing. "
                    "Skipping PostgreSQL integration test."
                )

@pytest.fixture
def mock_settings(monkeypatch):
    """
    Provides a clean Settings instance with default values,
    isolated from environment variables and .env files.
    """
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL",
        "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS",
        "LOG_LEVEL", "TZ", "MAX_SECTOR_WEIGHT", "MAX_THEME_WEIGHT",
        "MAX_MONTHLY_LOSS", "MAX_LIQUIDITY_PARTICIPATION_RATE",
        "MIN_CASH_RATIO", "MAX_OPEN_POSITIONS", "MAX_PORTFOLIO_DRAWDOWN",
        "KILL_SWITCH_ENABLED", "EMERGENCY_STOP_ENABLED",
        "LIVE_AUTO_ENABLED", "RECONCILIATION_INTERVAL_SECONDS"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)

    return Settings(_env_file=None)
