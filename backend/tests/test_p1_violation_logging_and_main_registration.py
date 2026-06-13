import pytest
import logging
import sys
import types
from unittest.mock import patch, MagicMock

from backend.logging_utils.logger import log_safety_violation
from backend.main import _init_guards, guard_registry


@pytest.fixture(autouse=True)
def reset_guard_registry():
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None
    yield
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None


@pytest.fixture
def caplog_safety(caplog):
    from backend.logging_utils.logger import get_logger
    logger = get_logger("safety.violation")
    logger.propagate = True
    logger.setLevel(logging.DEBUG)
    yield caplog
    logger.propagate = False


@pytest.fixture
def caplog_main(caplog):
    from backend.logging_utils.logger import get_logger
    logger = get_logger("backend.main")
    logger.propagate = True
    logger.setLevel(logging.DEBUG)
    yield caplog
    logger.propagate = False


class TestLogSafetyViolation:
    def test_basic_violation_logging(self, caplog_safety):
        log_safety_violation(
            violation_type="TEST_VIOLATION",
            severity="HIGH",
            details={"key": "value"}
        )
        
        assert len(caplog_safety.records) > 0
        record = caplog_safety.records[-1]
        assert record.levelno == logging.ERROR
        assert "SAFETY VIOLATION DETECTED: TEST_VIOLATION" in record.message
        assert record.extra_data["violation_type"] == "TEST_VIOLATION"
        assert record.extra_data["severity"] == "HIGH"
        assert record.extra_data["details"] == {"key": "value"}

    def test_violation_logging_with_kwargs(self, caplog_safety):
        log_safety_violation(
            violation_type="KWARG_VIOLATION",
            severity="CRITICAL",
            details={"foo": "bar"},
            custom_field="custom_value",
            another_field=123
        )
        
        record = caplog_safety.records[-1]
        assert record.extra_data["custom_field"] == "custom_value"
        assert record.extra_data["another_field"] == 123
        assert record.extra_data["violation_type"] == "KWARG_VIOLATION"

    def test_violation_logging_default_severity(self, caplog_safety):
        log_safety_violation(violation_type="DEFAULT_SEV")
        record = caplog_safety.records[-1]
        assert record.extra_data["severity"] == "CRITICAL"
        assert record.extra_data["details"] == {}


class TestInitGuards:
    @pytest.mark.asyncio
    async def test_init_guards_success(self):
        mock_risk_guard_instance = MagicMock()
        mock_ai_validator_instance = MagicMock()
        
        with patch("backend.risk.guard.RiskGuard", return_value=mock_risk_guard_instance), \
             patch("backend.ai.validator.AIDecisionValidator", return_value=mock_ai_validator_instance):
            await _init_guards()
            
        assert guard_registry.risk_guard is mock_risk_guard_instance
        assert guard_registry.ai_validator is mock_ai_validator_instance

    @pytest.mark.asyncio
    async def test_init_guards_risk_guard_exception(self, caplog_safety):
        mock_risk_guard_cls = MagicMock(side_effect=RuntimeError("RiskGuard init failed"))
        mock_ai_validator_cls = MagicMock(return_value=MagicMock())
        
        with patch("backend.risk.guard.RiskGuard", mock_risk_guard_cls), \
             patch("backend.ai.validator.AIDecisionValidator", mock_ai_validator_cls):
            with pytest.raises(RuntimeError, match="RiskGuard init failed"):
                await _init_guards()
                
        assert any("SAFETY VIOLATION DETECTED: GUARD_INIT_FAILURE" in r.message for r in caplog_safety.records)
        assert guard_registry.risk_guard is None
        
        violation_records = [r for r in caplog_safety.records if "GUARD_INIT_FAILURE" in r.message]
        assert len(violation_records) > 0
        extra = violation_records[0].extra_data
        assert extra["details"]["guard"] == "RiskGuard"
        assert "RiskGuard init failed" in extra["details"]["error"]

    @pytest.mark.asyncio
    async def test_init_guards_ai_validator_exception(self, caplog_safety):
        mock_risk_guard_cls = MagicMock(return_value=MagicMock())
        mock_ai_validator_cls = MagicMock(side_effect=ValueError("AI Validator init failed"))
        
        with patch("backend.risk.guard.RiskGuard", mock_risk_guard_cls), \
             patch("backend.ai.validator.AIDecisionValidator", mock_ai_validator_cls):
            with pytest.raises(ValueError, match="AI Validator init failed"):
                await _init_guards()
                
        assert any("SAFETY VIOLATION DETECTED: GUARD_INIT_FAILURE" in r.message for r in caplog_safety.records)
        assert guard_registry.ai_validator is None
        
        violation_records = [r for r in caplog_safety.records if "GUARD_INIT_FAILURE" in r.message]
        assert len(violation_records) > 0
        extra = violation_records[0].extra_data
        assert extra["details"]["guard"] == "AIDecisionValidator"
        assert "AI Validator init failed" in extra["details"]["error"]

    @pytest.mark.asyncio
    async def test_init_guards_import_error_risk_guard(self, caplog_main):
        mock_risk_mod = types.ModuleType("backend.risk.guard")
        mock_ai_mod = types.ModuleType("backend.ai.validator")
        mock_ai_mod.AIDecisionValidator = MagicMock(return_value=MagicMock())
        
        with patch.dict(sys.modules, {
            "backend.risk.guard": mock_risk_mod,
            "backend.ai.validator": mock_ai_mod
        }):
            await _init_guards()
            
        assert guard_registry.risk_guard is None
        assert guard_registry.ai_validator is not None
        assert any("Risk Guard initialization skipped" in r.message for r in caplog_main.records)

    @pytest.mark.asyncio
    async def test_init_guards_import_error_ai_validator(self, caplog_main):
        mock_risk_mod = types.ModuleType("backend.risk.guard")
        mock_risk_mod.RiskGuard = MagicMock(return_value=MagicMock())
        mock_ai_mod = types.ModuleType("backend.ai.validator")
        
        with patch.dict(sys.modules, {
            "backend.risk.guard": mock_risk_mod,
            "backend.ai.validator": mock_ai_mod
        }):
            await _init_guards()
            
        assert guard_registry.risk_guard is not None
        assert guard_registry.ai_validator is None
        assert any("AI Validator initialization skipped" in r.message for r in caplog_main.records)
