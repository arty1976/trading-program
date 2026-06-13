import pytest
from backend.config import Settings

ENV_VARS_TO_CLEAR = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL",
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_DRAWDOWN",
    "MAX_OPEN_POSITIONS", "MAX_SECTOR_WEIGHT", "MAX_THEME_WEIGHT",
    "MIN_CASH_RATIO", "MAX_LIQUIDITY_PARTICIPATION_RATE", "MAX_MONTHLY_LOSS",
    "MAX_SINGLE_ORDER_VALUE_KRW", "MAX_DAILY_TRADES", "KILL_SWITCH_ENABLED",
    "EMERGENCY_STOP_ENABLED", "RECONCILIATION_INTERVAL_SECONDS", "LOG_LEVEL", "TZ"
]

@pytest.fixture(autouse=True)
def clear_env(monkeypatch):
    for var in ENV_VARS_TO_CLEAR:
        monkeypatch.delenv(var, raising=False)

def test_risk_limits_defaults():
    s = Settings(_env_file=None)
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.MAX_POSITION_WEIGHT == 0.10
    assert s.MAX_PORTFOLIO_DRAWDOWN == -0.10
    assert s.MAX_OPEN_POSITIONS == 10
    assert s.MAX_SECTOR_WEIGHT == 0.30
    assert s.MAX_THEME_WEIGHT == 0.35
    assert s.MIN_CASH_RATIO == 0.10
    assert s.MAX_LIQUIDITY_PARTICIPATION_RATE == 0.005
    assert s.MAX_MONTHLY_LOSS == -0.06
    assert s.MAX_SINGLE_ORDER_VALUE_KRW == 2_000_000.0
    assert s.MAX_DAILY_TRADES == 30

def test_safety_settings_defaults():
    s = Settings(_env_file=None)
    assert s.KILL_SWITCH_ENABLED is True
    assert s.EMERGENCY_STOP_ENABLED is True
    assert s.RECONCILIATION_INTERVAL_SECONDS == 120
    assert s.LIVE_AUTO_ENABLED is False

def test_daily_loss_limit_negative_validation():
    s = Settings(_env_file=None, DAILY_LOSS_LIMIT=-0.05)
    assert s.DAILY_LOSS_LIMIT == -0.05

def test_daily_loss_limit_out_of_bounds():
    with pytest.raises(ValueError):
        Settings(_env_file=None, DAILY_LOSS_LIMIT=-1.5)
        
def test_max_position_weight_bounds():
    with pytest.raises(ValueError):
        Settings(_env_file=None, MAX_POSITION_WEIGHT=1.5)

def test_kis_account_password_and_open_positions():
    s = Settings(_env_file=None, KIS_ACCOUNT_PASSWORD="secret123", MAX_OPEN_POSITIONS=20)
    assert s.KIS_ACCOUNT_PASSWORD == "secret123"
    assert s.MAX_OPEN_POSITIONS == 20

def test_mode_matrix_dry_run():
    s = Settings(_env_file=None, TRADING_MODE="dry_run", KIS_ENV="")
    assert s.TRADING_MODE == "dry_run"

def test_mode_matrix_invalid():
    with pytest.raises(ValueError, match="strictly requires"):
        Settings(_env_file=None, TRADING_MODE="live_auto", KIS_ENV="virtual")


def test_documented_risk_aliases_are_supported():
    settings = Settings(
        _env_file=None,
        MONTHLY_LOSS_LIMIT=-0.07,
        MAX_DRAWDOWN_LIMIT=-0.12,
        RECONCILE_INTERVAL_SECONDS=180,
    )
    assert settings.MAX_MONTHLY_LOSS == -0.07
    assert settings.MAX_PORTFOLIO_DRAWDOWN == -0.12
    assert settings.RECONCILIATION_INTERVAL_SECONDS == 180
