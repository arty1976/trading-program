import pytest
from backend.config import Settings
from backend.risk.kill_switch import KillSwitch, KillSwitchError

@pytest.fixture
def settings():
    return Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        DAILY_LOSS_LIMIT=-0.02,
        MAX_PORTFOLIO_DRAWDOWN=-0.10,
        KILL_SWITCH_ENABLED=True,
        _env_file=None
    )

@pytest.fixture
def settings_disabled():
    return Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        DAILY_LOSS_LIMIT=-0.02,
        MAX_PORTFOLIO_DRAWDOWN=-0.10,
        KILL_SWITCH_ENABLED=False,
        _env_file=None
    )

@pytest.fixture
def ks(settings):
    return KillSwitch(settings=settings)

def test_initial_state(ks):
    assert ks.is_tripped is False
    assert ks.trip_reason is None

def test_trip_and_check(ks):
    ks.trip("Test reason")
    assert ks.is_tripped is True
    assert ks.trip_reason == "Test reason"
    with pytest.raises(KillSwitchError, match="Test reason"):
        ks.check()

def test_reset(ks):
    ks.trip("Test reason")
    ks.reset()
    assert ks.is_tripped is False
    ks.check() # Should not raise

def test_evaluate_circuit_breaker_daily_loss(ks):
    ks.evaluate_circuit_breaker(daily_pnl_pct=-0.03, max_drawdown=-0.05)
    assert ks.is_tripped is True
    assert "Daily loss limit breached" in ks.trip_reason

def test_evaluate_circuit_breaker_drawdown(ks):
    ks.evaluate_circuit_breaker(daily_pnl_pct=-0.01, max_drawdown=-0.15)
    assert ks.is_tripped is True
    assert "Max portfolio drawdown breached" in ks.trip_reason

def test_check_disabled(settings_disabled):
    ks = KillSwitch(settings=settings_disabled)
    ks.trip("Test reason")
    ks.check() # Should not raise because KILL_SWITCH_ENABLED is False
