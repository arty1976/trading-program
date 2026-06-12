import pytest
from pydantic import ValidationError
from backend.config import Settings, get_settings
import backend.config


@pytest.fixture(autouse=True)
def reset_settings_cache():
    """Reset the global settings instance before and after each test."""
    backend.config._settings_instance = None
    yield
    backend.config._settings_instance = None


def test_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == "dry_run"
    assert settings.KIS_ENV == ""
    assert settings.KIS_APP_KEY == ""
    assert settings.KIS_APP_SECRET == ""
    assert settings.KIS_ACCOUNT_NO == ""
    assert settings.KIS_ACCOUNT_PASSWORD == ""
    assert settings.DATABASE_URL == "postgresql+asyncpg://postgres:postgres@localhost:5432/quant_trading"
    assert settings.DAILY_LOSS_LIMIT == -0.02
    assert settings.MAX_SINGLE_STOCK_WEIGHT == 0.10
    assert settings.MAX_PORTFOLIO_WEIGHT == 0.90
    assert settings.LOG_LEVEL == "INFO"


def test_trading_mode_matrix_valid_dry_run():
    settings = Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="")
    assert settings.TRADING_MODE == "dry_run"


def test_trading_mode_matrix_valid_paper_trading():
    settings = Settings(_env_file=None, TRADING_MODE="paper_trading", KIS_ENV="")
    assert settings.TRADING_MODE == "paper_trading"


def test_trading_mode_matrix_valid_kis_virtual():
    settings = Settings(
        _env_file=None,
        TRADING_MODE="kis_virtual",
        KIS_ENV="virtual",
        KIS_APP_KEY="dummy_key",
        KIS_APP_SECRET="dummy_secret",
        KIS_ACCOUNT_NO="dummy_account"
    )
    assert settings.TRADING_MODE == "kis_virtual"


def test_trading_mode_matrix_valid_live_approval():
    settings = Settings(
        _env_file=None,
        TRADING_MODE="live_approval",
        KIS_ENV="real",
        KIS_APP_KEY="dummy_key",
        KIS_APP_SECRET="dummy_secret",
        KIS_ACCOUNT_NO="dummy_account"
    )
    assert settings.TRADING_MODE == "live_approval"


def test_trading_mode_matrix_invalid():
    with pytest.raises(ValidationError, match="requires KIS_ENV to be one of"):
        Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="virtual")
        
    with pytest.raises(ValidationError, match="requires KIS_ENV to be one of"):
        Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="")

    with pytest.raises(ValidationError, match="requires KIS_ENV to be one of"):
        Settings(_env_file=None, TRADING_MODE="live_approval", KIS_ENV="virtual")


def test_kis_api_keys_required_for_connected_modes():
    # Missing APP_KEY
    with pytest.raises(ValidationError, match="KIS_APP_KEY and KIS_APP_SECRET are required"):
        Settings(
            _env_file=None,
            TRADING_MODE="kis_virtual",
            KIS_ENV="virtual",
            KIS_APP_KEY="",
            KIS_APP_SECRET="dummy",
            KIS_ACCOUNT_NO="dummy"
        )
        
    # Missing APP_SECRET
    with pytest.raises(ValidationError, match="KIS_APP_KEY and KIS_APP_SECRET are required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_approval",
            KIS_ENV="real",
            KIS_APP_KEY="dummy",
            KIS_APP_SECRET="",
            KIS_ACCOUNT_NO="dummy"
        )

    # Missing ACCOUNT_NO
    with pytest.raises(ValidationError, match="KIS_ACCOUNT_NO is required"):
        Settings(
            _env_file=None,
            TRADING_MODE="live_auto",
            KIS_ENV="real",
            KIS_APP_KEY="dummy",
            KIS_APP_SECRET="dummy",
            KIS_ACCOUNT_NO=""
        )


def test_kis_api_keys_not_required_for_dry_run():
    settings = Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="")
    assert settings.KIS_APP_KEY == ""


def test_daily_loss_limit_validation():
    # Valid negative
    settings = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert settings.DAILY_LOSS_LIMIT == -0.05
    
    # Valid bounds
    Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.0)
    Settings(_env_file=None, DAILY_LOSS_LIMIT=1.0)
    
    # Invalid out of bounds
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.1)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.1)


def test_weight_limits_validation():
    # Valid
    Settings(_env_file=None, MAX_SINGLE_STOCK_WEIGHT=0.2, MAX_PORTFOLIO_WEIGHT=0.8)
    
    # Invalid single stock weight
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_SINGLE_STOCK_WEIGHT=1.1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_SINGLE_STOCK_WEIGHT=-0.1)
        
    # Invalid portfolio weight
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_WEIGHT=1.1)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_WEIGHT=-0.1)


def test_get_settings_caching():
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2


def test_env_var_override(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper_trading")
    monkeypatch.setenv("KIS_ENV", "")
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == "paper_trading"
