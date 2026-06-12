import pytest
import os
from pathlib import Path
from pydantic import SecretStr, ValidationError
from backend.config import Settings

ENV_VARS_TO_CLEAR = [
    "PROJECT_ROOT",
    "DATABASE_URL",
    "TRADING_MODE",
    "KIS_ENV",
    "KIS_APP_KEY",
    "KIS_APP_SECRET",
    "KIS_ACCOUNT_NO",
    "DAILY_LOSS_LIMIT",
    "MAX_POSITION_WEIGHT",
    "MAX_PORTFOLIO_STOCKS",
    "LOG_LEVEL",
]

@pytest.fixture(autouse=True)
def clear_env_vars(monkeypatch):
    """Clear all configuration environment variables before each test to ensure isolation."""
    for var in ENV_VARS_TO_CLEAR:
        monkeypatch.delenv(var, raising=False)

def test_defaults():
    """Verify that default values are correctly applied when no env vars are set."""
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == "dry_run"
    assert settings.KIS_ENV == ""
    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./dev.db"
    assert settings.DAILY_LOSS_LIMIT == -0.02
    assert settings.MAX_POSITION_WEIGHT == 0.10
    assert settings.MAX_PORTFOLIO_STOCKS == 10
    assert settings.LOG_LEVEL == "INFO"
    assert settings.KIS_APP_KEY.get_secret_value() == ""
    assert settings.KIS_APP_SECRET.get_secret_value() == ""
    assert settings.KIS_ACCOUNT_NO.get_secret_value() == ""

def test_env_var_override(monkeypatch):
    """Verify that environment variables correctly override default values."""
    monkeypatch.setenv("TRADING_MODE", "paper_trading")
    monkeypatch.setenv("KIS_ENV", "virtual")
    monkeypatch.setenv("DAILY_LOSS_LIMIT", "-0.05")
    monkeypatch.setenv("MAX_PORTFOLIO_STOCKS", "20")
    
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == "paper_trading"
    assert settings.KIS_ENV == "virtual"
    assert settings.DAILY_LOSS_LIMIT == -0.05
    assert settings.MAX_PORTFOLIO_STOCKS == 20

def test_trading_mode_kis_env_matrix_valid():
    """Verify valid combinations of TRADING_MODE and KIS_ENV."""
    Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="")
    Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="virtual")
    Settings(_env_file=None, TRADING_MODE="paper_trading", KIS_ENV="")
    Settings(_env_file=None, TRADING_MODE="paper_trading", KIS_ENV="virtual")
    Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="virtual")
    Settings(_env_file=None, TRADING_MODE="live_approval", KIS_ENV="real", 
             KIS_APP_KEY="key", KIS_APP_SECRET="secret", KIS_ACCOUNT_NO="acc")
    Settings(_env_file=None, TRADING_MODE="live_auto", KIS_ENV="real",
             KIS_APP_KEY="key", KIS_APP_SECRET="secret", KIS_ACCOUNT_NO="acc")

def test_trading_mode_kis_env_matrix_invalid():
    """Verify that invalid combinations of TRADING_MODE and KIS_ENV raise ValidationError."""
    with pytest.raises(ValidationError, match="incompatible with KIS_ENV"):
        Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="real")
        
    with pytest.raises(ValidationError, match="incompatible with KIS_ENV"):
        Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="real")
        
    with pytest.raises(ValidationError, match="incompatible with KIS_ENV"):
        Settings(_env_file=None, TRADING_MODE="live_approval", KIS_ENV="virtual",
                 KIS_APP_KEY="key", KIS_APP_SECRET="secret", KIS_ACCOUNT_NO="acc")

def test_live_mode_requires_credentials():
    """Verify that live trading modes require KIS API credentials."""
    with pytest.raises(ValidationError, match="requires KIS_APP_KEY"):
        Settings(_env_file=None, TRADING_MODE="live_approval", KIS_ENV="real")
        
    with pytest.raises(ValidationError, match="requires KIS_APP_KEY"):
        Settings(_env_file=None, TRADING_MODE="live_auto", KIS_ENV="real",
                 KIS_APP_KEY="key", KIS_ACCOUNT_NO="acc")

def test_trading_parameters_bounds():
    """Verify that trading parameters enforce their defined bounds."""
    # DAILY_LOSS_LIMIT out of bounds
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.5)
        
    # MAX_POSITION_WEIGHT out of bounds
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=-0.1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=1.5)
        
    # MAX_PORTFOLIO_STOCKS out of bounds
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_STOCKS=0)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_STOCKS=101)

def test_secret_str_handling():
    """Verify that sensitive credentials are stored as SecretStr and not leaked in string representations."""
    settings = Settings(_env_file=None, KIS_APP_KEY="my_secret_key")
    assert isinstance(settings.KIS_APP_KEY, SecretStr)
    assert settings.KIS_APP_KEY.get_secret_value() == "my_secret_key"
    assert "my_secret_key" not in str(settings.KIS_APP_KEY)

def test_project_root_default():
    """Verify that PROJECT_ROOT defaults to the repository root directory."""
    settings = Settings(_env_file=None)
    assert isinstance(settings.PROJECT_ROOT, Path)
    # The default is parent.parent of backend/config.py, which should be the repo root
    assert settings.PROJECT_ROOT.name != "backend"
