import sys
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from backend.main import _init_guards, guard_registry, async_main


@pytest.fixture(autouse=True)
def reset_registry():
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None
    yield
    guard_registry.risk_guard = None
    guard_registry.ai_validator = None


@pytest.mark.asyncio
async def test_init_guards_success():
    mock_risk_mod = MagicMock()
    mock_risk_mod.RiskGuard.return_value = "RISK_GUARD_INSTANCE"
    
    mock_ai_mod = MagicMock()
    mock_ai_mod.AIDecisionValidator.return_value = "AI_VALIDATOR_INSTANCE"
    
    with patch.dict(sys.modules, {
        "backend.risk.guard": mock_risk_mod,
        "backend.ai.validator": mock_ai_mod
    }):
        await _init_guards()
        
    assert guard_registry.risk_guard == "RISK_GUARD_INSTANCE"
    assert guard_registry.ai_validator == "AI_VALIDATOR_INSTANCE"


@pytest.mark.asyncio
async def test_init_guards_import_error():
    with patch.dict(sys.modules, {
        "backend.risk.guard": None,
        "backend.ai.validator": None
    }):
        with pytest.raises(RuntimeError, match="Required guard initialization failed"):
            await _init_guards()


@pytest.mark.asyncio
async def test_init_guards_generic_exception_risk_guard():
    mock_risk_mod = MagicMock()
    mock_risk_mod.RiskGuard.side_effect = RuntimeError("RiskGuard init failed")
    
    with patch.dict(sys.modules, {"backend.risk.guard": mock_risk_mod}):
        with patch("backend.main.log_safety_violation") as mock_log:
            with pytest.raises(RuntimeError, match="Required guard initialization failed: RiskGuard"):
                await _init_guards()
                
            mock_log.assert_called_once_with(
                violation_type="GUARD_INIT_FAILURE",
                severity="CRITICAL",
                details={"guard": "RiskGuard", "error": "RiskGuard init failed"}
            )


@pytest.mark.asyncio
async def test_init_guards_generic_exception_ai_validator():
    mock_risk_mod = MagicMock()
    mock_risk_mod.RiskGuard.return_value = "RISK_GUARD_INSTANCE"
    
    mock_ai_mod = MagicMock()
    mock_ai_mod.AIDecisionValidator.side_effect = ValueError("AI Validator init failed")
    
    with patch.dict(sys.modules, {
        "backend.risk.guard": mock_risk_mod,
        "backend.ai.validator": mock_ai_mod
    }):
        with patch("backend.main.log_safety_violation") as mock_log:
            with pytest.raises(RuntimeError, match="Required guard initialization failed: AIDecisionValidator"):
                await _init_guards()
                
            mock_log.assert_called_once_with(
                violation_type="GUARD_INIT_FAILURE",
                severity="CRITICAL",
                details={"guard": "AIDecisionValidator", "error": "AI Validator init failed"}
            )


@pytest.mark.asyncio
async def test_async_main_startup_gate_success():
    with patch("backend.main.parse_args") as mock_args, \
         patch("backend.main.get_settings") as mock_settings, \
         patch("backend.main.init_db", new_callable=AsyncMock) as mock_init_db, \
         patch("backend.main._init_guards", new_callable=AsyncMock) as mock_init_guards, \
         patch("backend.run_trading_day.run_trading_day", new_callable=AsyncMock) as mock_run:
        
        mock_args.return_value = MagicMock(selfcheck=False, date=None)
        mock_settings.return_value = MagicMock()
        
        await async_main()
        
        mock_init_db.assert_awaited_once()
        mock_init_guards.assert_awaited_once()
        mock_run.assert_awaited_once()


@pytest.mark.asyncio
async def test_async_main_settings_validation_failure():
    with patch("backend.main.parse_args") as mock_args, \
         patch("backend.main.get_settings") as mock_settings:
        
        mock_args.return_value = MagicMock(selfcheck=False, date=None)
        mock_settings.side_effect = ValueError("Invalid settings matrix")
        
        with pytest.raises(ValueError, match="Invalid settings matrix"):
            await async_main()


@pytest.mark.asyncio
async def test_async_main_selfcheck_success():
    with patch("backend.main.parse_args") as mock_args, \
         patch("backend.main.get_settings") as mock_settings, \
         patch("backend.main.init_db", new_callable=AsyncMock) as mock_init_db, \
         patch("backend.main._init_guards", new_callable=AsyncMock) as mock_init_guards, \
         patch("backend.db.test_connection", new_callable=AsyncMock) as mock_test_conn:
        
        mock_args.return_value = MagicMock(selfcheck=True, date=None)
        mock_settings.return_value = MagicMock()
        
        await async_main()
        
        mock_init_db.assert_awaited_once()
        mock_init_guards.assert_awaited_once()
        mock_test_conn.assert_awaited_once()
