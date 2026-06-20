import pytest
from unittest.mock import patch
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
        ks.reset(operator_name="TEST_OPERATOR", reason="Unit test reset")
        assert ks.is_tripped is False
        assert ks.trip_reason is None
        assert ks.tripped_at is None
        ks.check()  # Should not raise

    def test_reset_requires_operator_and_reason(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.trip("Test reason")
        with pytest.raises(ValueError, match="operator_name"):
            ks.reset(operator_name="", reason="valid reason")
        with pytest.raises(ValueError, match="reason"):
            ks.reset(operator_name="TEST_OPERATOR", reason="")
        assert ks.is_tripped is True

    def test_reset_emits_operator_audit(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.trip("Test reason")
        with patch("backend.risk.kill_switch.log_safety_violation") as audit:
            ks.reset(operator_name="TEST_OPERATOR", reason="Reviewed and cleared")
        assert audit.call_args.kwargs["violation_type"] == "KILL_SWITCH_RESET"
        assert audit.call_args.kwargs["details"]["operator_name"] == "TEST_OPERATOR"

    def test_trip_and_reset_reasons_are_masked(self, mock_settings):
        ks = KillSwitch(settings=mock_settings)
        ks.trip("app_secret=do-not-log")
        assert "do-not-log" not in ks.trip_reason
        with patch("backend.risk.kill_switch.log_safety_violation") as audit:
            ks.reset(
                operator_name="TEST_OPERATOR",
                reason="password=do-not-log-either",
            )
        details = audit.call_args.kwargs["details"]
        assert "do-not-log" not in str(details)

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
