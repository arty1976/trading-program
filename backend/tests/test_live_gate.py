import pytest
import asyncio
from backend.risk.live_gate import (
    ApprovalRejectedError,
    ApprovalTimeoutError,
    LiveAutoDisabledError,
    OperatorApprovalGate,
)

pytestmark = pytest.mark.asyncio

class TestOperatorApprovalGate:
    async def test_request_approval_auto_approve_non_live(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "TRADING_MODE", "dry_run")
        gate = OperatorApprovalGate(settings=mock_settings, timeout_seconds=1.0)
        # Should return immediately without waiting
        await gate.request_approval("intent-1", {"symbol": "005930"})

    async def test_request_approval_live_mode_approve(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "TRADING_MODE", "dry_run")
        gate = OperatorApprovalGate(settings=mock_settings, timeout_seconds=5.0)
        monkeypatch.setattr(gate.settings, "TRADING_MODE", "live_approval")
        
        async def approve_later():
            await asyncio.sleep(0.1)
            gate.approve("intent-1")
            
        asyncio.create_task(approve_later())
        await gate.request_approval("intent-1", {"symbol": "005930"})
        assert "intent-1" not in gate.pending_approvals

    async def test_request_approval_live_mode_reject(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "TRADING_MODE", "dry_run")
        gate = OperatorApprovalGate(settings=mock_settings, timeout_seconds=5.0)
        monkeypatch.setattr(gate.settings, "TRADING_MODE", "live_approval")
        
        async def reject_later():
            await asyncio.sleep(0.1)
            gate.reject("intent-1")
            
        asyncio.create_task(reject_later())
        with pytest.raises(ApprovalRejectedError):
            await gate.request_approval("intent-1", {"symbol": "005930"})

    async def test_request_approval_live_mode_timeout(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "TRADING_MODE", "dry_run")
        gate = OperatorApprovalGate(settings=mock_settings, timeout_seconds=0.1)
        monkeypatch.setattr(gate.settings, "TRADING_MODE", "live_approval")
        
        with pytest.raises(ApprovalTimeoutError):
            await gate.request_approval("intent-1", {"symbol": "005930"})

    async def test_live_auto_requires_explicit_policy_enablement(self, mock_settings, monkeypatch):
        monkeypatch.setattr(mock_settings, "TRADING_MODE", "live_auto")
        monkeypatch.setattr(mock_settings, "LIVE_AUTO_ENABLED", False)
        gate = OperatorApprovalGate(settings=mock_settings)
        with pytest.raises(LiveAutoDisabledError):
            await gate.request_approval("intent-1", {"symbol": "005930"})
