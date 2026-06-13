import pytest
from backend.risk.kill_switch import KillSwitch, KillSwitchError


class TestKillSwitch:
    def test_initial_state(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        assert ks.is_tripped is False
        assert ks.trip_reason is None
        assert ks.tripped_at is None

    def test_trip_and_check(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.trip("Test reason")
        assert ks.is_tripped is True
        assert ks.trip_reason == "Test reason"
        assert ks.tripped_at is not None
        
        with pytest.raises(KillSwitchError, match="Test reason"):
            ks.check()

    def test_reset(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.trip("Test reason")
        ks.reset()
        assert ks.is_tripped is False
        assert ks.trip_reason is None
        assert ks.tripped_at is None
        ks.check()  # Should not raise

    def test_check_disabled(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "KILL_SWITCH_ENABLED", False)
        ks = KillSwitch(settings=mock_settings)
        ks.trip("Test reason")
        # check() should not raise if disabled
        ks.check()

    def test_evaluate_circuit_breaker_daily_loss(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        # Default DAILY_LOSS_LIMIT is -0.02
        ks.evaluate_circuit_breaker(daily_pnl_pct=-0.03, max_drawdown=-0.05)
        assert ks.is_tripped is True
        assert "Daily loss limit breached" in ks.trip_reason

    def test_evaluate_circuit_breaker_drawdown(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        # Default MAX_PORTFOLIO_DRAWDOWN is -0.10
        ks.evaluate_circuit_breaker(daily_pnl_pct=-0.01, max_drawdown=-0.15)
        assert ks.is_tripped is True
        assert "Max portfolio drawdown breached" in ks.trip_reason

    def test_evaluate_circuit_breaker_pass(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.evaluate_circuit_breaker(daily_pnl_pct=-0.01, max_drawdown=-0.05)
        assert ks.is_tripped is False
