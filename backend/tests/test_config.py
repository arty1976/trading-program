import pytest
import os
import backend.config as config_module
from backend.config import Settings, get_settings, get_settings_for_mode

ENV_VARS = [
    "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET", 
    "KIS_ACCOUNT_NO", "KIS_ACCOUNT_PASSWORD", "DATABASE_URL", 
    "DAILY_LOSS_LIMIT", "MAX_POSITION_WEIGHT", "MAX_OPEN_POSITIONS", 
    "LOG_LEVEL", "TZ", "MAX_PORTFOLIO_ITEMS", "MIN_AI_CONFIDENCE",
    "MIN_AI_CONFIDENCE_BUY", "MIN_AI_CONFIDENCE_SELL",
    "MIN_AI_CONFIDENCE_HOLD", "MIN_AI_CONFIDENCE_REDUCE",
    "MIN_AI_CONFIDENCE_EXIT"
]

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)

def test_settings_defaults():
    s = Settings(_env_file=None)
    assert s.TRADING_MODE == "dry_run"
    assert s.KIS_ENV == ""
    assert s.DAILY_LOSS_LIMIT == -0.02
    assert s.MAX_POSITION_WEIGHT == 0.10
    assert s.MIN_AI_CONFIDENCE_BUY == 0.75
    assert s.MIN_AI_CONFIDENCE_EXIT == 0.55
    assert s.MAX_OPEN_POSITIONS == 10
    assert s.KILL_SWITCH_ENABLED is True
    assert s.EMERGENCY_STOP_ENABLED is True

def test_specific_fields():
    s = Settings(_env_file=None)
    assert hasattr(s, "KIS_ACCOUNT_PASSWORD")
    assert s.KIS_ACCOUNT_PASSWORD is None
    # The prompt mentions MAX_PORTFOLIO_ITEMS and TZ, but the actual config uses MAX_OPEN_POSITIONS
    assert hasattr(s, "MAX_OPEN_POSITIONS")
    assert s.MAX_OPEN_POSITIONS == 10


def test_generic_ai_confidence_is_legacy_fallback():
    settings = Settings(_env_file=None, MIN_AI_CONFIDENCE=0.66)
    assert settings.MIN_AI_CONFIDENCE_BUY == 0.66
    assert settings.MIN_AI_CONFIDENCE_EXIT == 0.66


def test_decision_confidence_overrides_legacy_fallback():
    settings = Settings(
        _env_file=None,
        MIN_AI_CONFIDENCE=0.66,
        MIN_AI_CONFIDENCE_BUY=0.80,
    )
    assert settings.MIN_AI_CONFIDENCE_BUY == 0.80
    assert settings.MIN_AI_CONFIDENCE_EXIT == 0.66

def test_settings_matrix_validation_error():
    with pytest.raises(ValueError, match="strictly requires .* but got"):
        Settings(_env_file=None, TRADING_MODE="kis_virtual", KIS_ENV="")

def test_settings_live_mode_missing_secrets():
    with pytest.raises(ValueError, match="is required"):
        Settings(
            _env_file=None, 
            TRADING_MODE="live_approval", 
            KIS_ENV="real",
            KIS_APP_KEY="key",
            KIS_APP_SECRET="secret",
        )

def test_get_settings_singleton():
    s1 = get_settings()
    s2 = get_settings()
    assert s1 is s2
    assert isinstance(s1, Settings)


def test_get_settings_for_mode_revalidates_matrix(monkeypatch):
    monkeypatch.setattr(config_module, "settings", Settings(_env_file=None))
    with pytest.raises(ValueError, match="strictly requires"):
        get_settings_for_mode("live_auto")
