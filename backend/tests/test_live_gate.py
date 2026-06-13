import pytest
import asyncio
from backend.config import Settings
from backend.risk.live_gate import (
    OperatorApprovalGate, 
    ApprovalTimeoutError, 
    ApprovalRejectedError
)

@pytest.fixture
def settings_live_approval():
    return Settings(
        TRADING_MODE="live_approval",
        KIS_ENV="real",
        KIS_APP_KEY="key",
        KIS_APP_SECRET="secret",
        KIS_ACCOUNT_NO="12345678",
        KIS_ACCOUNT_PASSWORD="pass",
        _env_file=None
    )

@pytest.fixture
def settings_dry_run():
    return Settings(
        TRADING_MODE="dry_run",
        KIS_ENV="",
        _env_file=None
    )

def test_auto_approve_dry_run(settings_dry_run):
    gate = OperatorApprovalGate(settings=settings_dry_run)
    asyncio.run(gate.request_approval("intent-1", {"symbol": "005930"}))

def test_manual_approve(settings_live_approval):
    gate = OperatorApprovalGate(settings=settings_live_approval, timeout_seconds=2.0)
    
    async def run_test():
        async def approve_later():
            await asyncio.sleep(0.1)
            gate.approve("intent-2")
            
        asyncio.create_task(approve_later())
        await gate.request_approval("intent-2", {"symbol": "005930"})
        assert "intent-2" not in gate.pending_approvals

    asyncio.run(run_test())

def test_manual_reject(settings_live_approval):
    gate = OperatorApprovalGate(settings=settings_live_approval, timeout_seconds=2.0)
    
    async def run_test():
        async def reject_later():
            await asyncio.sleep(0.1)
            gate.reject("intent-3")
            
        asyncio.create_task(reject_later())
        with pytest.raises(ApprovalRejectedError):
            await gate.request_approval("intent-3", {"symbol": "005930"})

    asyncio.run(run_test())

def test_timeout(settings_live_approval):
    gate = OperatorApprovalGate(settings=settings_live_approval, timeout_seconds=0.1)
    
    async def run_test():
        with pytest.raises(ApprovalTimeoutError):
            await gate.request_approval("intent-4", {"symbol": "005930"})
            
    asyncio.run(run_test())
