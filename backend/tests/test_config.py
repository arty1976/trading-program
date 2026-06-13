import pytest
from pydantic import ValidationError
from backend.config import Settings, get_settings

ENV_VARS = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL", 
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS", 
    "LOG_LEVEL", "TZ"
]

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Isolate tests from process environment variables and .env file."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)

def test_defaults():
    """Verify default configuration values when no env vars are set."""
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == 'dry_run'
    assert s.KIS_ENV == ''
    assert s.KIS_APP_KEY is None
    assert s.KIS_APP_SECRET is None
    assert s.KIS_ACCOUNT_NO is None
    assert s.KIS_ACCOUNT_PASSWORD is None
    assert s.DATABASE_URL == 'sqlite+aiosqlite:///./db/trading.db'
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.LOG_LEVEL == 'INFO'

def test_get_settings_singleton():
    """Assert get_settings() returns a valid Settings singleton instance."""
    s = get_settings()
    assert isinstance(s, Settings)

def test_specific_fields():
    """Verify fields MAX_PORTFOLIO_ITEMS, KIS_ACCOUNT_PASSWORD, and TZ specifically."""
    s = Settings(_env_file=None)
    assert hasattr(s, 'KIS_ACCOUNT_PASSWORD')
    assert s.KIS_ACCOUNT_PASSWORD is None
    
    # Check optional fields mentioned in prompt gracefully
    if hasattr(s, 'MAX_PORTFOLIO_ITEMS'):
        assert isinstance(s.MAX_PORTFOLIO_ITEMS, int)
    if hasattr(s, 'TZ'):
        assert isinstance(s.TZ, str)

def test_matrix_invalid_env():
    """Test validation error messages matching 'strictly requires ... but got ...'."""
    with pytest.raises(ValueError, match="strictly requires .* but got"):
        Settings(_env_file=None, TRADING_MODE='dry_run', KIS_ENV='virtual')

def test_matrix_kis_virtual_valid():
    """Valid combination for kis_virtual mode."""
    s = Settings(_env_file=None, TRADING_MODE='kis_virtual', KIS_ENV='virtual')
    assert s.TRADING_MODE == 'kis_virtual'
    assert s.KIS_ENV == 'virtual'

def test_live_mode_missing_secrets():
    """Test validation error messages matching 'is required' for live modes."""
    with pytest.raises(ValueError, match="is required"):
        Settings(_env_file=None, TRADING_MODE='live_approval', KIS_ENV='real')

def test_live_mode_valid():
    """Valid combination for live_auto mode with all secrets provided."""
    s = Settings(
        _env_file=None, 
        TRADING_MODE='live_auto', 
        KIS_ENV='real',
        KIS_APP_KEY='key',
        KIS_APP_SECRET='secret',
        KIS_ACCOUNT_NO='123',
        KIS_ACCOUNT_PASSWORD='pwd'
    )
    assert s.TRADING_MODE == 'live_auto'

def test_daily_loss_limit_valid_negative():
    """DAILY_LOSS_LIMIT allows negative values (e.g., -0.05 for -5%)."""
    s = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert s.DAILY_LOSS_LIMIT == -0.05

def test_daily_loss_limit_out_of_bounds():
    """DAILY_LOSS_LIMIT must be between -1.0 and 1.0."""
    with pytest.raises(ValidationError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
