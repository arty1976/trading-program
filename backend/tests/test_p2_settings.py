import pytest
from decimal import Decimal
from pydantic import ValidationError
from backend.config import Settings, get_settings_for_mode

def test_p2_settings_valid_weights():
    # Standard valid settings should initialize without error
    settings = Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        FACTOR_WEIGHT_VALUE=0.20,
        FACTOR_WEIGHT_MOMENTUM=0.25,
        FACTOR_WEIGHT_QUALITY=0.20,
        FACTOR_WEIGHT_LOW_VOLATILITY=0.10,
        FACTOR_WEIGHT_LIQUIDITY=0.10,
        FACTOR_WEIGHT_FUTURES_CONFIRMATION=0.10,
        FACTOR_WEIGHT_EVENT_RISK=0.05
    )
    assert settings.FACTOR_WEIGHT_VALUE == 0.20
    assert settings.config_hash is not None


def test_p2_settings_invalid_weights_sum():
    # Weights sum to 0.99, which violates the sum constraint
    with pytest.raises(ValidationError) as excinfo:
        Settings(
            TRADING_MODE="dry_run",
            KIS_ENV="",
            FACTOR_WEIGHT_VALUE=0.20,
            FACTOR_WEIGHT_MOMENTUM=0.24, # 0.25 -> 0.24
            FACTOR_WEIGHT_QUALITY=0.20,
            FACTOR_WEIGHT_LOW_VOLATILITY=0.10,
            FACTOR_WEIGHT_LIQUIDITY=0.10,
            FACTOR_WEIGHT_FUTURES_CONFIRMATION=0.10,
            FACTOR_WEIGHT_EVENT_RISK=0.05
        )
    assert "Factor weights must sum to 1.0" in str(excinfo.value)


def test_p2_settings_weight_out_of_bounds():
    # One weight is negative, which violates bounds check
    with pytest.raises(ValidationError) as excinfo:
        Settings(
            TRADING_MODE="dry_run",
            KIS_ENV="",
            FACTOR_WEIGHT_VALUE=-0.10,
            FACTOR_WEIGHT_MOMENTUM=0.55,
            FACTOR_WEIGHT_QUALITY=0.20,
            FACTOR_WEIGHT_LOW_VOLATILITY=0.10,
            FACTOR_WEIGHT_LIQUIDITY=0.10,
            FACTOR_WEIGHT_FUTURES_CONFIRMATION=0.10,
            FACTOR_WEIGHT_EVENT_RISK=0.05
        )
    assert "FACTOR_WEIGHT_VALUE must be between 0.0 and 1.0" in str(excinfo.value)


def test_p2_settings_multipliers_ordering():
    # Multiplier ordering constraint: RISK_ON >= NEUTRAL >= RISK_OFF >= PANIC
    # Here RISK_OFF is greater than NEUTRAL, violating the constraint
    with pytest.raises(ValidationError) as excinfo:
        Settings(
            TRADING_MODE="dry_run",
            KIS_ENV="",
            REGIME_MULTIPLIER_RISK_ON=1.0,
            REGIME_MULTIPLIER_NEUTRAL=0.5,
            REGIME_MULTIPLIER_RISK_OFF=0.8, # neutral is 0.5
            REGIME_MULTIPLIER_PANIC=0.0
        )
    assert "Regime multipliers order constraint violated" in str(excinfo.value)


def test_p2_settings_negative_thresholds_allowed():
    # Negative trend/basis thresholds are valid and should be allowed
    settings = Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        REGIME_TREND_THRESHOLD=-1.5,
        REGIME_BASIS_THRESHOLD=-2.5
    )
    assert settings.REGIME_TREND_THRESHOLD == -1.5
    assert settings.REGIME_BASIS_THRESHOLD == -2.5


def test_p2_settings_collector_max_retries_zero():
    # collector max retries = 0 should be allowed to disable retries
    settings = Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        COLLECTOR_MAX_RETRIES=0
    )
    assert settings.COLLECTOR_MAX_RETRIES == 0


def test_p2_settings_config_hash_changes_on_parameter_change():
    # Assert changing any P2 setting modifies the config_hash
    settings_1 = Settings(TRADING_MODE="dry_run", KIS_ENV="", FACTOR_WEIGHT_VALUE=0.20, FACTOR_WEIGHT_MOMENTUM=0.25)
    settings_2 = Settings(TRADING_MODE="dry_run", KIS_ENV="", FACTOR_WEIGHT_VALUE=0.21, FACTOR_WEIGHT_MOMENTUM=0.24)
    assert settings_1.config_hash != settings_2.config_hash


def test_p2_settings_config_hash_excludes_credentials():
    # Modifying credentials should not change the config_hash
    settings_1 = Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        KIS_APP_KEY="key1",
        KIS_APP_SECRET="secret1"
    )
    settings_2 = Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        KIS_APP_KEY="key2",
        KIS_APP_SECRET="secret2"
    )
    assert settings_1.config_hash == settings_2.config_hash


def test_p2_settings_load_from_example(monkeypatch):
    # Test that settings can be populated from values matching .env.example
    # (after KIS_ENV fix: TRADING_MODE=dry_run, KIS_ENV=)
    monkeypatch.setenv("TRADING_MODE", "dry_run")
    monkeypatch.setenv("KIS_ENV", "")
    monkeypatch.setenv("FACTOR_WEIGHT_VALUE", "0.20")
    monkeypatch.setenv("FACTOR_WEIGHT_MOMENTUM", "0.25")
    monkeypatch.setenv("FACTOR_WEIGHT_QUALITY", "0.20")
    monkeypatch.setenv("FACTOR_WEIGHT_LOW_VOLATILITY", "0.10")
    monkeypatch.setenv("FACTOR_WEIGHT_LIQUIDITY", "0.10")
    monkeypatch.setenv("FACTOR_WEIGHT_FUTURES_CONFIRMATION", "0.10")
    monkeypatch.setenv("FACTOR_WEIGHT_EVENT_RISK", "0.05")
    monkeypatch.setenv("EOD_MIN_COMPLETENESS", "0.98")
    monkeypatch.setenv("QUOTE_MAX_AGE_REGULAR_SECONDS", "5")
    monkeypatch.setenv("QUOTE_MAX_AGE_CLOSE_SECONDS", "60")
    monkeypatch.setenv("QUOTE_MAX_SPREAD_RATIO", "0.01")
    monkeypatch.setenv("COLLECTOR_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("COLLECTOR_MAX_RETRIES", "3")
    monkeypatch.setenv("COLLECTOR_RATE_LIMIT_PER_SECOND", "5.0")
    monkeypatch.setenv("REGIME_TREND_THRESHOLD", "0.0")
    monkeypatch.setenv("REGIME_BASIS_THRESHOLD", "0.0")
    monkeypatch.setenv("REGIME_VOLATILITY_THRESHOLD", "0.02")
    monkeypatch.setenv("REGIME_MULTIPLIER_RISK_ON", "1.0")
    monkeypatch.setenv("REGIME_MULTIPLIER_NEUTRAL", "0.8")
    monkeypatch.setenv("REGIME_MULTIPLIER_RISK_OFF", "0.3")
    monkeypatch.setenv("REGIME_MULTIPLIER_PANIC", "0.0")
    monkeypatch.setenv("DART_MANIFEST_MAX_AGE_MINUTES", "1440")
    monkeypatch.setenv("CORPORATE_ACTION_MANIFEST_MAX_AGE_MINUTES", "1440")

    settings = Settings(_env_file=None)
    assert settings.TRADING_MODE == "dry_run"
    assert settings.KIS_ENV == ""
    assert settings.FACTOR_WEIGHT_VALUE == 0.20
