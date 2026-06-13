import pytest
from pydantic import ValidationError, SecretStr
from backend.config import Settings, get_settings

ENV_VARS_TO_CLEAR = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL",
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS",
    "LOG_LEVEL", "TZ", "PROJECT_ROOT"
]

@pytest.fixture(autouse=True)
def clear_env(monkeypatch):
    for var in ENV_VARS_TO_CLEAR:
        monkeypatch.delenv(var, raising=False)

def test_settings_defaults():
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == "dry_run"
    assert s.KIS_ENV == ""
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.MAX_POSITION_WEIGHT == 0.10
    assert s.MAX_PORTFOLIO_ITEMS == 10
    assert s.LOG_LEVEL == "INFO"
    assert s.TZ == "Asia/Seoul"
    assert s.DATABASE_URL == "sqlite+aiosqlite:///./trading.db"

def test_get_settings_singleton_and_fields():
    s = get_settings()
    assert isinstance(s, Settings)
    assert get_settings() is s
    
    assert isinstance(s.MAX_PORTFOLIO_ITEMS, int)
    assert isinstance(s.KIS_ACCOUNT_PASSWORD, SecretStr)
    assert isinstance(s.TZ, str)

def test_trading_mode_kis_env_validation_dry_run():
    s = Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="")
    assert s.TRADING_MODE == "dry_run"
    
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV '' but got 'virtual'"):
        Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="virtual")

def test_trading_mode_kis_env_validation_kis_virtual():
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV 'virtual' but got ''"):
        Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="")
        
    s = Settings(
        _env_file=None, 
        TRADING_MODE="kis_virtual", 
        KIS_ENV="virtual",
        KIS_APP_KEY="key",
        KIS_APP_SECRET="secret",
        KIS_ACCOUNT_NO="acc",
        KIS_ACCOUNT_PASSWORD="pwd"
    )
    assert s.TRADING_MODE == "kis_virtual"

def test_trading_mode_kis_env_validation_live():
    with pytest.raises(ValidationError, match="strictly requires KIS_ENV 'real' but got 'virtual'"):
        Settings(
            _env_file=None, 
            TRADING_MODE="live_approval", 
            KIS_ENV="virtual",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
            KIS_ACCOUNT_NO="acc",
            KIS_ACCOUNT_PASSWORD="pwd"
        )

def test_active_modes_require_credentials():
    active_modes = ["kis_virtual", "live_approval", "live_auto"]
    expected_envs = {"kis_virtual": "virtual", "live_approval": "real", "live_auto": "real"}
    
    for mode in active_modes:
        env = expected_envs[mode]
        
        with pytest.raises(ValidationError, match="KIS_APP_KEY is required"):
            Settings(
                _env_file=None, TRADING_MODE=mode, KIS_ENV=env,
                KIS_APP_KEY="", KIS_APP_SECRET="secret",
                KIS_ACCOUNT_NO="acc", KIS_ACCOUNT_PASSWORD="pwd"
            )
            
        with pytest.raises(ValidationError, match="KIS_APP_SECRET is required"):
            Settings(
                _env_file=None, TRADING_MODE=mode, KIS_ENV=env,
                KIS_APP_KEY="key", KIS_APP_SECRET="",
                KIS_ACCOUNT_NO="acc", KIS_ACCOUNT_PASSWORD="pwd"
            )
            
        with pytest.raises(ValidationError, match="KIS_ACCOUNT_NO is required"):
            Settings(
                _env_file=None, TRADING_MODE=mode, KIS_ENV=env,
                KIS_APP_KEY="key", KIS_APP_SECRET="secret",
                KIS_ACCOUNT_NO="", KIS_ACCOUNT_PASSWORD="pwd"
            )
            
        with pytest.raises(ValidationError, match="KIS_ACCOUNT_PASSWORD is required"):
            Settings(
                _env_file=None, TRADING_MODE=mode, KIS_ENV=env,
                KIS_APP_KEY="key", KIS_APP_SECRET="secret",
                KIS_ACCOUNT_NO="acc", KIS_ACCOUNT_PASSWORD=""
            )

def test_daily_loss_limit_validation():
    s = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert s.DAILY_LOSS_LIMIT == -0.05
    
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=1.5)

def test_max_position_weight_validation():
    s = Settings(_env_file=None, MAX_POSITION_WEIGHT=0.5)
    assert s.MAX_POSITION_WEIGHT == 0.5
    
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=-0.1)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=1.1)

def test_max_portfolio_items_validation():
    s = Settings(_env_file=None, MAX_PORTFOLIO_ITEMS=20)
    assert s.MAX_PORTFOLIO_ITEMS == 20
    
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_ITEMS=0)
        
    with pytest.raises(ValidationError):
        Settings(_env_file=None, MAX_PORTFOLIO_ITEMS=101)

def test_env_var_loading(monkeypatch):
    monkeypatch.setenv("TRADING_MODE", "paper_trading")
    monkeypatch.setenv("KIS_ENV", "")
    monkeypatch.setenv("MAX_PORTFOLIO_ITEMS", "15")
    monkeypatch.setenv("DAILY_LOSS_LIMIT", "-0.05")
    
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == "paper_trading"
    assert s.MAX_PORTFOLIO_ITEMS == 15
    assert s.DAILY_LOSS_LIMIT == -0.05
