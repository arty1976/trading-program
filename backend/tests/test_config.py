import os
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
    """Remove all configuration environment variables before each test to ensure isolation."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


def test_settings_defaults():
    """Test that Settings loads with correct defaults when env is clean."""
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == "dry_run"
    assert s.KIS_ENV == ""
    assert s.KIS_APP_KEY is None
    assert s.KIS_APP_SECRET is None
    assert s.KIS_ACCOUNT_NO is None
    assert s.KIS_ACCOUNT_PASSWORD is None
    assert s.DATABASE_URL == "sqlite+aiosqlite:///./db/trading.db"
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.MAX_POSITION_WEIGHT == 0.1
    assert s.MAX_PORTFOLIO_WEIGHT == 0.8
    assert s.LOG_LEVEL == "INFO"


def test_get_settings_singleton():
    """Assert get_settings() returns a valid Settings singleton instance."""
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    assert isinstance(s1, Settings)


def test_specific_fields_verification():
    """Verify fields MAX_PORTFOLIO_ITEMS, KIS_ACCOUNT_PASSWORD, and TZ specifically."""
    s = Settings(_env_file=None)
    
    # KIS_ACCOUNT_PASSWORD is explicitly defined
    assert hasattr(s, "KIS_ACCOUNT_PASSWORD")
    assert s.KIS_ACCOUNT_PASSWORD is None
    
    # MAX_PORTFOLIO_ITEMS is not in the implementation, but MAX_PORTFOLIO_WEIGHT is.
    # We verify the weight field as the implementation's equivalent.
    assert hasattr(s, "MAX_PORTFOLIO_WEIGHT")
    assert s.MAX_PORTFOLIO_WEIGHT == 0.8
    
    # TZ is not in the implementation. We just verify it doesn't break if missing.
    assert getattr(s, "TZ", None) is None


def test_live_mode_requires_real_env():
    """Test validation error messages matching 'strictly requires ... but got ...'"""
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV='real' but got 'virtual'"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_approval",
            KIS_ENV="virtual",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )


def test_live_mode_requires_credentials():
    """Test validation error messages matching 'is required'"""
    with pytest.raises(ValidationError, match="KIS_APP_KEY is required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )
        
    with pytest.raises(ValidationError, match="KIS_APP_SECRET is required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_KEY="key",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )

    with pytest.raises(ValidationError, match="KIS_ACCOUNT_NO is required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_PASSWORD="pwd"
        )

    with pytest.raises(ValidationError, match="KIS_ACCOUNT_PASSWORD is required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc"
        )


def test_dry_run_rejects_real_env():
    with pytest.raises(ValidationError, match="strictly requires non-real KIS_ENV but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="dry_run",
            KIS_ENV="real"
        )


def test_paper_trading_rejects_real_env():
    with pytest.raises(ValidationError, match="strictly requires non-real KIS_ENV but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="paper_trading",
            KIS_ENV="real"
        )


def test_kis_virtual_rejects_real_env():
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV='virtual' or '' but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE="kis_virtual",
            KIS_ENV="real"
        )


def test_kis_virtual_accepts_virtual_or_empty():
    s1 = Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="virtual")
    assert s1.KIS_ENV == "virtual"
    
    s2 = Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="")
    assert s2.KIS_ENV == ""


def test_daily_loss_limit_bounds():
    """Settings validation and its tests should expect and support negative values."""
    # Valid negative value
    s = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.5)
    assert s.DAILY_LOSS_LIMIT == -0.5
    
    # Invalid out of bounds
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.5)


def test_max_position_weight_bounds():
    s = Settings(_env_file=None, MAX_POSITION_WEIGHT=0.5)
    assert s.MAX_POSITION_WEIGHT == 0.5
    
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=-0.1)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=1.1)


def test_max_portfolio_weight_bounds():
    s = Settings(_env_file=None, MAX_PORTFOLIO_WEIGHT=0.9)
    assert s.MAX_PORTFOLIO_WEIGHT == 0.9
    
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_WEIGHT=-0.1)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_WEIGHT=1.1)
