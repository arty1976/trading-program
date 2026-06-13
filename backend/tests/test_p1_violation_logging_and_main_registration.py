import pytest
import logging
import json
import sys
from unittest.mock import patch, MagicMock

from backend.logging_utils import log_safety_violation, get_logger, JsonMaskingFormatter
from backend.main import _init_guards, guard_registry


@pytest.fixture(autouse=True)
def reset_guard_registry():
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None
    guard_registry.kill_switch = None
    guard_registry.live_gate = None
    yield
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None
    guard_registry.kill_switch = None
    guard_registry.live_gate = None


class TestLogSafetyViolation:
    def test_log_safety_violation_basic(self):
        with patch("backend.logging_utils.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger
            
            log_safety_violation(
                violation_type="TEST_VIOLATION",
                severity="HIGH",
                details={"key": "value"},
                extra_key="extra_value"
            )
            
            mock_get_logger.assert_called_once_with("safety.violation")
            mock_logger.error.assert_called_once()
            args, kwargs = mock_logger.error.call_args
            
            assert "SAFETY VIOLATION DETECTED: TEST_VIOLATION" in args[0]
            extra_data = kwargs["extra"]["extra_data"]
            assert extra_data["violation_type"] == "TEST_VIOLATION"
            assert extra_data["severity"] == "HIGH"
            assert extra_data["details"] == {"key": "value"}
            assert extra_data["extra_key"] == "extra_value"

    def test_log_safety_violation_defaults(self):
        with patch("backend.logging_utils.logger.get_logger") as mock_get_logger:
            mock_logger = MagicMock()
            mock_get_logger.return_value = mock_logger
            
            log_safety_violation(violation_type="DEFAULT_TEST")
            
            args, kwargs = mock_logger.error.call_args
            extra_data = kwargs["extra"]["extra_data"]
            assert extra_data["severity"] == "CRITICAL"
            assert extra_data["details"] == {}

    def test_log_safety_violation_json_formatting(self):
        logger = logging.getLogger("test_safety_json")
        logger.setLevel(logging.DEBUG)
        logger.handlers.clear()
        
        formatter = JsonMaskingFormatter()
        handler = logging.StreamHandler()
        handler.setFormatter(formatter)
        logger.addHandler(handler)
        
        record = logger.makeRecord(
            name="test_safety_json",
            level=logging.ERROR,
            fn="test.py",
            lno=1,
            msg="SAFETY VIOLATION DETECTED: TEST",
            args=(),
            exc_info=None,
            extra={"extra_data": {"violation_type": "TEST", "severity": "CRITICAL"}}
        )
        
        formatted = formatter.format(record)
        parsed = json.loads(formatted)
        
        assert parsed["message"] == "SAFETY VIOLATION DETECTED: TEST"
        assert parsed["extra"]["violation_type"] == "TEST"
        assert parsed["extra"]["severity"] == "CRITICAL"


class TestInitGuards:
    @pytest.mark.asyncio
    async def test_init_guards_success(self):
        await _init_guards()
        
        from backend.risk.guard import RiskGuard
        from backend.ai.validator import AIDecisionValidator
        from backend.risk.kill_switch import KillSwitch
        from backend.risk.live_gate import OperatorApprovalGate
        
        assert isinstance(guard_registry.risk_guard, RiskGuard)
        assert isinstance(guard_registry.ai_validator, AIDecisionValidator)
        assert isinstance(guard_registry.kill_switch, KillSwitch)
        assert isinstance(guard_registry.live_gate, OperatorApprovalGate)

    @pytest.mark.asyncio
    async def test_init_guards_import_error_skips(self):
        with patch.dict(sys.modules, {
            'backend.risk.guard': None,
            'backend.ai.validator': None,
            'backend.risk.kill_switch': None,
            'backend.risk.live_gate': None,
        }):
            await _init_guards()
            
        assert guard_registry.risk_guard is None
        assert guard_registry.ai_validator is None
        assert guard_registry.kill_switch is None
        assert guard_registry.live_gate is None

    @pytest.mark.asyncio
    async def test_init_guards_runtime_error_raises_and_logs(self):
        from backend.risk.guard import RiskGuard
        
        with patch.object(RiskGuard, '__init__', side_effect=RuntimeError("Initialization failed")):
            with patch("backend.main.log_safety_violation") as mock_log_violation:
                with pytest.raises(RuntimeError, match="Initialization failed"):
                    await _init_guards()
                    
                mock_log_violation.assert_called_once_with(
                    violation_type="GUARD_INIT_FAILURE",
                    severity="CRITICAL",
                    details={"guard": "RiskGuard", "error": "Initialization failed"}
                )