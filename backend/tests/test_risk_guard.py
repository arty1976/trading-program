import pytest
from backend.risk.guard import RiskGuard
from backend.utils.exceptions import RiskLimitExceededError


class TestRiskGuard:
    def test_check_stock_weight_pass(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        result = guard.check_stock_weight("005930", 0.05)
        assert result.passed is True
        assert result.rule_name == "stock_weight"

    def test_check_stock_weight_fail(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MAX_POSITION_WEIGHT is 0.10
        result = guard.check_stock_weight("005930", 0.15)
        assert result.passed is False
        assert "exceeds max" in result.message

    def test_check_sector_theme_weight(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MAX_SECTOR_WEIGHT is 0.30 and MAX_THEME_WEIGHT is 0.35
        assert guard.check_sector_theme_weight("sector", "IT", 0.20).passed is True
        assert guard.check_sector_theme_weight("sector", "IT", 0.40).passed is False
        assert guard.check_sector_theme_weight("theme", "AI", 0.20).passed is True
        assert guard.check_sector_theme_weight("theme", "AI", 0.40).passed is False

    def test_check_daily_loss(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default DAILY_LOSS_LIMIT is -0.02
        assert guard.check_daily_loss(-0.01).passed is True
        assert guard.check_daily_loss(-0.02).passed is False
        assert guard.check_daily_loss(-0.05).passed is False

    def test_check_monthly_loss(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MAX_MONTHLY_LOSS is -0.06
        assert guard.check_monthly_loss(-0.05).passed is True
        assert guard.check_monthly_loss(-0.06).passed is False
        assert guard.check_monthly_loss(-0.15).passed is False

    def test_check_liquidity(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MAX_LIQUIDITY_PARTICIPATION_RATE is 0.01
        assert guard.check_liquidity(1_000_000, 1_000_000_000).passed is True
        assert guard.check_liquidity(20_000_000, 1_000_000_000).passed is False
        assert guard.check_liquidity(1_000_000, 0).passed is False

    def test_check_cash_ratio(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MIN_CASH_RATIO is 0.10
        assert guard.check_cash_ratio(0.10).passed is True
        assert guard.check_cash_ratio(0.05).passed is False
        assert guard.check_cash_ratio(0.01).passed is False

    def test_check_open_positions(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Default MAX_OPEN_POSITIONS is 10
        assert guard.check_open_positions(5).passed is True
        assert guard.check_open_positions(9).passed is True
        assert guard.check_open_positions(10).passed is False
        assert guard.check_open_positions(15).passed is False

    def test_order_value_and_daily_trade_limits(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        assert guard.check_order_value(1_000_000).passed is True
        assert guard.check_order_value(3_000_000).passed is False
        assert guard.check_daily_trade_count(29).passed is True
        assert guard.check_daily_trade_count(30).passed is False

    def test_validate_pre_trade_pass(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        # Should not raise
        guard.validate_pre_trade(
            symbol="005930",
            proposed_stock_weight=0.05,
            sector_name="IT",
            proposed_sector_weight=0.20,
            theme_name="AI",
            proposed_theme_weight=0.20,
            daily_pnl_pct=-0.01,
            monthly_pnl_pct=-0.05,
            order_value=1_000_000,
            avg_daily_value_20d=1_000_000_000,
            current_cash_ratio=0.10,
            current_open_positions=5,
        )

    def test_validate_pre_trade_fail_stock_weight(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        with pytest.raises(RiskLimitExceededError, match="exceeds max"):
            guard.validate_pre_trade(
                symbol="005930",
                proposed_stock_weight=0.15,
                sector_name="IT",
                proposed_sector_weight=0.20,
                theme_name="AI",
                proposed_theme_weight=0.20,
                daily_pnl_pct=-0.01,
                monthly_pnl_pct=-0.05,
                order_value=1_000_000,
                avg_daily_value_20d=1_000_000_000,
                current_cash_ratio=0.10,
                current_open_positions=5,
            )

    def test_validate_pre_trade_fail_daily_loss(self, mock_settings):
        guard = RiskGuard(settings=mock_settings)
        with pytest.raises(RiskLimitExceededError, match="Daily loss"):
            guard.validate_pre_trade(
                symbol="005930",
                proposed_stock_weight=0.05,
                sector_name="IT",
                proposed_sector_weight=0.20,
                theme_name="AI",
                proposed_theme_weight=0.20,
                daily_pnl_pct=-0.05,
                monthly_pnl_pct=-0.05,
                order_value=1_000_000,
                avg_daily_value_20d=1_000_000_000,
                current_cash_ratio=0.10,
                current_open_positions=5,
            )
