import pytest
from backend.config import Settings
from backend.risk.guard import RiskGuard
from backend.utils.exceptions import RiskLimitExceededError

@pytest.fixture
def settings():
    return Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        MAX_POSITION_WEIGHT=0.10,
        MAX_SECTOR_WEIGHT=0.30,
        MAX_THEME_WEIGHT=0.30,
        DAILY_LOSS_LIMIT=-0.02,
        MAX_MONTHLY_LOSS=-0.10,
        MAX_LIQUIDITY_PARTICIPATION_RATE=0.01,
        MIN_CASH_RATIO=0.05,
        MAX_PORTFOLIO_DRAWDOWN=-0.10,
        KILL_SWITCH_ENABLED=True,
        _env_file=None
    )

@pytest.fixture
def guard(settings):
    return RiskGuard(settings=settings)

def test_check_stock_weight_pass(guard):
    res = guard.check_stock_weight("005930", 0.05)
    assert res.passed is True
    assert res.rule_name == "stock_weight"

def test_check_stock_weight_fail(guard):
    res = guard.check_stock_weight("005930", 0.15)
    assert res.passed is False
    assert "exceeds max" in res.message

def test_check_sector_weight_pass(guard):
    res = guard.check_sector_theme_weight("sector", "IT", 0.20)
    assert res.passed is True

def test_check_sector_weight_fail(guard):
    res = guard.check_sector_theme_weight("sector", "IT", 0.40)
    assert res.passed is False

def test_check_theme_weight_fail(guard):
    res = guard.check_sector_theme_weight("theme", "AI", 0.40)
    assert res.passed is False

def test_check_daily_loss_pass(guard):
    res = guard.check_daily_loss(-0.01)
    assert res.passed is True

def test_check_daily_loss_fail(guard):
    res = guard.check_daily_loss(-0.03)
    assert res.passed is False

def test_check_monthly_loss_pass(guard):
    res = guard.check_monthly_loss(-0.05)
    assert res.passed is True

def test_check_monthly_loss_fail(guard):
    res = guard.check_monthly_loss(-0.15)
    assert res.passed is False

def test_check_liquidity_pass(guard):
    res = guard.check_liquidity(1000, 1000000)
    assert res.passed is True

def test_check_liquidity_fail(guard):
    res = guard.check_liquidity(20000, 1000000)
    assert res.passed is False

def test_check_liquidity_invalid_avg(guard):
    res = guard.check_liquidity(1000, 0)
    assert res.passed is False

def test_check_cash_ratio_pass(guard):
    res = guard.check_cash_ratio(0.10)
    assert res.passed is True

def test_check_cash_ratio_fail(guard):
    res = guard.check_cash_ratio(0.01)
    assert res.passed is False

def test_validate_pre_trade_pass(guard):
    guard.validate_pre_trade(
        symbol="005930",
        proposed_stock_weight=0.05,
        sector_name="IT",
        proposed_sector_weight=0.20,
        theme_name="AI",
        proposed_theme_weight=0.20,
        daily_pnl_pct=-0.01,
        monthly_pnl_pct=-0.05,
        order_value=1000,
        avg_daily_value_20d=1000000,
        current_cash_ratio=0.10,
    )

def test_validate_pre_trade_fail_stock_weight(guard):
    with pytest.raises(RiskLimitExceededError):
        guard.validate_pre_trade(
            symbol="005930",
            proposed_stock_weight=0.15,
            sector_name=None,
            proposed_sector_weight=None,
            theme_name=None,
            proposed_theme_weight=None,
            daily_pnl_pct=-0.01,
            monthly_pnl_pct=-0.05,
            order_value=1000,
            avg_daily_value_20d=1000000,
            current_cash_ratio=0.10,
        )
