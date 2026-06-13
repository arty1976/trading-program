import pytest
from pydantic import ValidationError

from backend.config import Settings, get_settings, TradingMode, KisEnv

ENV_VARS_TO_CLEAR = [
    "TRADING_MODE",
    "KIS_ENV",
    "KIS_APP_KEY",
    "KIS_APP_SECRET",
    "KIS_ACCOUNT_NO",
    "KIS_ACCOUNT_PASSWORD",
    "DATABASE_URL",
    "DAILY_LOSS_LIMIT",
    "MAX_POSITION_WEIGHT",
    "MAX_PORTFOLIO_ITEMS",
    "LOG_LEVEL",
    "TZ",
    "PROJECT_ROOT",
]


@pytest.fixture(autouse=True)
def clear_env_vars(monkeypatch):
    """Isolate tests from local .env and process environment variables."""
    for var in ENV_VARS_TO_CLEAR:
        monkeypatch.delenv(var, raising=False)


def test_settings_defaults():
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == TradingMode.DRY_RUN
    assert settings.KIS_ENV == KisEnv.NONE
    assert settings.DATABASE_URL == "sqlite+aiosqlite:///./trading.db"
    assert settings.DAILY_LOSS_LIMIT == -0.02
    assert settings.MAX_POSITION_WEIGHT == 0.10
    assert settings.MAX_PORTFOLIO_ITEMS == 10
    assert settings.LOG_LEVEL == "INFO"
    assert settings.TZ == "Asia/Seoul"


def test_get_settings_singleton():
    s = get_settings()
    assert isinstance(s, Settings)
    # Verify fields specifically as requested
    assert isinstance(s.MAX_PORTFOLIO_ITEMS, int)
    assert hasattr(s.KIS_ACCOUNT_PASSWORD, "get_secret_value")
    assert isinstance(s.TZ, str)


def test_specific_fields_override():
    settings = Settings(
        _env_file=None,
        MAX_PORTFOLIO_ITEMS=20,
        KIS_ACCOUNT_PASSWORD="secret123",
        TZ="UTC"
    )
    assert settings.MAX_PORTFOLIO_ITEMS == 20
    assert settings.KIS_ACCOUNT_PASSWORD.get_secret_value() == "secret123"
    assert settings.TZ == "UTC"


def test_trading_mode_kis_env_matrix_validation_error():
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV 'virtual' but got 'real'"):
        Settings(
            _env_file=None,
            TRADING_MODE=TradingMode.KIS_VIRTUAL,
            KIS_ENV=KisEnv.REAL,
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )


def test_active_mode_requires_kis_app_key():
    with pytest.raises(ValidationError, match="KIS_APP_KEY is required"):
        Settings(
            _env_file=None,
            TRADING_MODE=TradingMode.LIVE_APPROVAL,
            KIS_ENV=KisEnv.REAL,
            KIS_APP_KEY="",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )


def test_active_mode_requires_kis_app_secret():
    with pytest.raises(ValidationError, match="KIS_APP_SECRET is required"):
        Settings(
            _env_file=None,
            TRADING_MODE=TradingMode.LIVE_AUTO,
            KIS_ENV=KisEnv.REAL,
            KIS_APP_KEY="key",
            KIS_APP_SECRET="",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )


def test_active_mode_requires_kis_account_no():
    with pytest.raises(ValidationError, match="KIS_ACCOUNT_NO is required"):
        Settings(
            _env_file=None,
            TRADING_MODE=TradingMode.KIS_VIRTUAL,
            KIS_ENV=KisEnv.VIRTUAL,
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="",
            KIS_ACCOUNT_PASSWORD="pwd"
        )


def test_active_mode_requires_kis_account_password():
    with pytest.raises(ValidationError, match="KIS_ACCOUNT_PASSWORD is required"):
        Settings(
            _env_file=None,
            TRADING_MODE=TradingMode.KIS_VIRTUAL,
            KIS_ENV=KisEnv.VIRTUAL,
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD=""
        )


def test_daily_loss_limit_negative_value():
    settings = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert settings.DAILY_LOSS_LIMIT == -0.05


def test_daily_loss_limit_out_of_bounds():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.5)


def test_max_position_weight_bounds():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=-0.1)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=1.1)


def test_max_portfolio_items_bounds():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_ITEMS=0)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_ITEMS=101)


def test_env_var_loading(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper_trading")
    monkeypatch.delenv("KIS_ENV", raising=False)
    monkeypatch.setenv("MAX_PORTFOLIO_ITEMS", "15")
    
    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == TradingMode.PAPER_TRADING
    assert settings.KIS_ENV == KisEnv.NONE
    assert settings.MAX_PORTFOLIO_ITEMS == 15
