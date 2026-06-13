import pytest
from pydantic import ValidationError
from backend.config import Settings, get_settings

ENV_VARS = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL",
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_WEIGHT",
    "MAX_PORTFOLIO_ITEMS", "LOG_LEVEL", "TZ"
]

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Remove all configuration environment variables before each test."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)

def test_settings_defaults():
    """Test that Settings loads with correct defaults when env vars are absent."""
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == "dry_run"
    assert s.KIS_ENV == ""
    assert s.DATABASE_URL == "sqlite+aiosqlite:///./db/trading.db"
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.MAX_POSITION_WEIGHT == 0.10
    assert s.MAX_PORTFOLIO_WEIGHT == 1.0
    assert s.LOG_LEVEL == "INFO"

def test_get_settings_singleton():
    """Assert get_settings() returns a valid Settings singleton instance."""
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    assert isinstance(s1, Settings)

def test_specific_fields():
    """Verify fields KIS_ACCOUNT_PASSWORD, and ensure extra fields like MAX_PORTFOLIO_ITEMS and TZ are ignored."""
    s = Settings(_env_file=None, KIS_ACCOUNT_PASSWORD="secret123", MAX_PORTFOLIO_ITEMS=10, TZ="Asia/Seoul")
    assert s.KIS_ACCOUNT_PASSWORD == "secret123"
    # MAX_PORTFOLIO_ITEMS and TZ are not defined in the Settings model and extra="ignore"
    assert not hasattr(s, "MAX_PORTFOLIO_ITEMS")
    assert not hasattr(s, "TZ")
    assert hasattr(s, "MAX_PORTFOLIO_WEIGHT")

def test_daily_loss_limit_negative():
    """DAILY_LOSS_LIMIT should support negative values (e.g., -0.02)."""
    s = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert s.DAILY_LOSS_LIMIT == -0.05

def test_daily_loss_limit_validation():
    """DAILY_LOSS_LIMIT must be between -1.0 and 1.0."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.5)

def test_live_approval_requires_real_env():
    """TRADING_MODE 'live_approval' strictly requires KIS_ENV='real'."""
    with pytest.raises(ValueError, match="strictly requires KIS_ENV='real' but got 'virtual'"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_approval",
            KIS_ENV="virtual",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pw"
        )

def test_live_auto_requires_credentials():
    """Live modes require all KIS credentials."""
    with pytest.raises(ValueError, match="KIS_APP_KEY is required for TRADING_MODE 'live_auto'"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pw"
        )

def test_kis_virtual_requires_virtual_env():
    """TRADING_MODE 'kis_virtual' strictly requires KIS_ENV='virtual' or ''."""
    with pytest.raises(ValueError, match="strictly requires KIS_ENV='virtual' or '' but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="kis_virtual",
            KIS_ENV="real",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pw"
        )

def test_dry_run_rejects_real_env():
    """TRADING_MODE 'dry_run' strictly requires KIS_ENV!='real'."""
    with pytest.raises(ValueError, match="strictly requires KIS_ENV!='real' but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="dry_run",
            KIS_ENV="real"
        )

def test_paper_trading_rejects_real_env():
    """TRADING_MODE 'paper_trading' strictly requires KIS_ENV!='real'."""
    with pytest.raises(ValueError, match="strictly requires KIS_ENV!='real' but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="paper_trading",
            KIS_ENV="real"
        )
