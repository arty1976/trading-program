import os
import sys
import asyncio
import hashlib
import uuid
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
from typing import Any
import pytest
import pytest_asyncio
from sqlalchemy import select, create_engine
from sqlalchemy.engine.reflection import Inspector
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata

from backend.db.session import get_session, engine
from backend.db.base import Base
from backend.db.models.trade import OperatorApproval
from backend.trading.trading_modes import TradingMode
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.approval_gate import (
    OperatorApprovalGate,
    OperatorApprovalResult,
    approve_operator_request,
    reject_operator_request,
)
from backend.trading.pipeline import run_trading_pipeline, PipelineResult
from backend.execution.order_state_machine import OrderStateError
from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionPayload
from backend.risk.risk_result import RiskGuardResult
from backend.logging.audit_events import AuditEvent

KST = ZoneInfo("Asia/Seoul")

# Helper function to create contexts
def make_context(mode: TradingMode) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 18),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-18",
            "open_price": 70_000.0,
            "high_price": 71_000.0,
            "low_price": 69_000.0,
            "close_price": 70_000.0,
            "volume": 1_000_000,
            "prev_close_price": 70_000.0,
        },
        portfolio_snapshot={
            "total_equity": 10_000_000.0,
            "cash": 5_000_000.0,
            "current_symbol_weight": 0.0,
            "daily_pnl": 0.0,
            "monthly_pnl": 0.0,
            "max_drawdown": 0.0,
            "pending_orders": [],
        },
        account_snapshot={},
        market_snapshot={
            "avg_trading_value_20d": 1_000_000_000.0,
            "bid_ask_spread_pct": 0.001,
            "volatility_20d": 0.01,
            "is_market_open": True,
            "market_regime": "risk_on",
        },
        source="KRX",
        run_id="run-p3-08-test",
        strategy_id="strategy-p3-08-test",
    )

class MockIntent:
    def __init__(self, **kwargs):
        self.order_intent_id = kwargs.get("order_intent_id", "INT_TEST_123")
        self.client_order_id = kwargs.get("client_order_id", "CL_TEST_123")
        self.symbol = kwargs.get("symbol", "005930")
        self.side = kwargs.get("side", "BUY")
        self.decision = kwargs.get("decision", "BUY")
        self.quantity = kwargs.get("quantity", 10)
        self.price = kwargs.get("price", 70000.0)
        self.notional_value = kwargs.get("notional_value", 700000.0)
        self.valid_until = kwargs.get("valid_until", datetime.now(KST) + timedelta(minutes=5))

    def model_dump(self, mode=None):
        return {
            "order_intent_id": self.order_intent_id,
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side,
            "decision": self.decision,
            "quantity": self.quantity,
            "price": self.price,
            "notional_value": self.notional_value,
            "valid_until": self.valid_until.isoformat() if isinstance(self.valid_until, datetime) else self.valid_until,
        }

@pytest.mark.asyncio
async def test_simulated_modes_auto_approval():
    # 1. Test dry_run, paper_trading, kis_virtual auto approval
    for mode in [TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL]:
        ctx = make_context(mode)
        intent = MockIntent(order_intent_id=f"INT_AUTO_{mode}")
        gate = OperatorApprovalGate()
        
        res = await gate.process_approval(ctx, intent)
        assert res.status == "APPROVED"
        assert res.operator_name == "SYSTEM"
        assert res.approval_id is not None

        # Verify DB record
        async with get_session() as session:
            stmt = select(OperatorApproval).where(OperatorApproval.approval_id == res.approval_id)
            db_res = await session.execute(stmt)
            record = db_res.scalar_one()
            assert record.status == "APPROVED"
            assert record.operator_name == "SYSTEM"

@pytest.mark.asyncio
async def test_live_approval_manual_approve():
    # 2. Test manual approval by updating DB record concurrently
    ctx = make_context(TradingMode.LIVE_APPROVAL)
    intent = MockIntent(order_intent_id="INT_LIVE_APPROVE")
    gate = OperatorApprovalGate(polling_interval=0.1, max_wait_seconds=5)

    # We can run process_approval as a task and query DB after it creates the record
    gate_task = asyncio.create_task(gate.process_approval(ctx, intent))
    
    # Wait for record to appear in DB
    approval_id = None
    for _ in range(20):
        await asyncio.sleep(0.05)
        async with get_session() as session:
            stmt = select(OperatorApproval).where(OperatorApproval.order_intent_id == "INT_LIVE_APPROVE")
            db_res = await session.execute(stmt)
            record = db_res.scalar_one_or_none()
            if record:
                approval_id = record.approval_id
                break
    
    assert approval_id is not None
    # Now approve it
    await approve_operator_request(approval_id, operator_name="TEST_OP", reason="Approved by unit test")
    
    res = await gate_task
    assert res.status == "APPROVED"
    assert res.operator_name == "TEST_OP"
    assert res.reason == "Approved by unit test"

@pytest.mark.asyncio
async def test_live_approval_manual_reject():
    # 3. Test manual rejection
    ctx = make_context(TradingMode.LIVE_APPROVAL)
    intent = MockIntent(order_intent_id="INT_LIVE_REJECT")
    gate = OperatorApprovalGate(polling_interval=0.1, max_wait_seconds=5)

    gate_task = asyncio.create_task(gate.process_approval(ctx, intent))
    
    approval_id = None
    for _ in range(20):
        await asyncio.sleep(0.05)
        async with get_session() as session:
            stmt = select(OperatorApproval).where(OperatorApproval.order_intent_id == "INT_LIVE_REJECT")
            db_res = await session.execute(stmt)
            record = db_res.scalar_one_or_none()
            if record:
                approval_id = record.approval_id
                break
                
    assert approval_id is not None
    await reject_operator_request(approval_id, operator_name="TEST_OP", reason="Rejected by unit test")
    
    res = await gate_task
    assert res.status == "REJECTED"
    assert res.operator_name == "TEST_OP"
    assert res.reason == "Rejected by unit test"

@pytest.mark.asyncio
async def test_live_approval_expiration():
    # 4. Test expiration
    ctx = make_context(TradingMode.LIVE_APPROVAL)
    # Set valid_until to 1 second in the future
    intent = MockIntent(
        order_intent_id="INT_LIVE_EXPIRE",
        valid_until=datetime.now(KST) + timedelta(seconds=1)
    )
    gate = OperatorApprovalGate(polling_interval=0.1, max_wait_seconds=5)
    
    res = await gate.process_approval(ctx, intent)
    assert res.status == "EXPIRED"
    assert "expired" in res.reason.lower()

@pytest.mark.asyncio
async def test_live_auto_fail_closed():
    # 5. Test live_auto mode fail closed block
    ctx = make_context(TradingMode.LIVE_AUTO)
    intent = MockIntent(order_intent_id="INT_LIVE_AUTO")
    gate = OperatorApprovalGate()
    
    with pytest.raises(OrderStateError) as exc:
        await gate.process_approval(ctx, intent)
    
    assert "does not support mode: live_auto" in str(exc.value)
    
    # DB record should be REJECTED
    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.order_intent_id == "INT_LIVE_AUTO")
        db_res = await session.execute(stmt)
        record = db_res.scalar_one()
        assert record.status == "REJECTED"
        assert "fail-closed block" in record.reason

# Helper trackers/functions for pipeline tests
class PipelineTracker:
    def __init__(self):
        self.calls = []
        self.qwen_decision = {
            "symbol": "005930",
            "decision": "BUY",
            "confidence": 0.85,
            "target_weight": 0.05,
            "max_order_value": 1_000_000,
            "valid_until": (datetime.now(KST) + timedelta(minutes=10)).isoformat(),
            "reason_codes": ["POSITIVE_20D_MOMENTUM"],
            "risk_notes": ["CASH_RATIO_SUFFICIENT"],
            "invalidate_if": ["DATA_QUALITY_FAILURE"],
        }
        self.ai_val_status = "PASS"
        self.risk_status = "PASS"
        self.oms_called = False

    async def signal(self, context):
        self.calls.append("signal")
        return "BUY"

    async def qwen(self, context, signal):
        self.calls.append("qwen")
        return self.qwen_decision

    async def validator(self, context, raw_decision):
        self.calls.append("validator")
        payload = raw_decision
        if isinstance(raw_decision, dict):
            payload = AIDecisionPayload(**raw_decision)

        if self.ai_val_status == "WARN":
            return AIDecisionValidationResult.warn_result(
                validated_decision=payload,
                reason="AI warning simulated",
                warnings=["AI_CONFIDENCE_LOW"],
                confidence_threshold=0.75,
            )
        elif self.ai_val_status == "FAIL":
            return AIDecisionValidationResult.fail_result(
                reason="AI fail simulated",
                violation_codes=["MALFORMED_JSON"]
            )
        return AIDecisionValidationResult.pass_result(
            validated_decision=payload,
            confidence_threshold=0.75,
        )

    async def candidate(self, context, decision):
        self.calls.append("candidate")
        return MockIntent(order_intent_id="INT_PIPE_TEST")

    async def risk(self, context, candidate_order):
        self.calls.append("risk")
        if self.risk_status == "WARN":
            return RiskGuardResult.warn_result(
                warnings=["MAX_POSITION_WEIGHT_EXCEEDED"],
                original_order=candidate_order,
                adjusted_order=candidate_order,
                risk_score=10.0,
                audit_event=None,
            )
        elif self.risk_status == "FAIL":
            return RiskGuardResult.fail_result(
                reason="Risk fail simulated",
                violation_codes=["DAILY_LOSS_LIMIT_EXCEEDED"],
                warnings=[],
                original_order=candidate_order,
                adjusted_order=None,
                risk_score=25.0,
                audit_event=None,
            )
        return RiskGuardResult.pass_result(
            original_order=candidate_order,
            adjusted_order=candidate_order,
            audit_event=None,
        )

    async def oms(self, context, order):
        self.calls.append("oms")
        self.oms_called = True
        return {"order_record": "submitted"}

@pytest.mark.asyncio
async def test_ai_warn_live_approval_bypasses_early_block():
    # 6. AI WARN + live_approval flows all the way to OperatorApprovalGate
    tracker = PipelineTracker()
    tracker.ai_val_status = "WARN"
    ctx = make_context(TradingMode.LIVE_APPROVAL)

    # Use a dummy approval gate fn that returns APPROVED immediately so pipeline completes
    async def dummy_gate(context, intent):
        return OperatorApprovalResult(
            status="APPROVED",
            operator_name="TEST_OP",
            reason="Approved immediately",
            approval_id="APP_PIPE_WARN_AI"
        )

    res = await run_trading_pipeline(
        ctx,
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=tracker.validator,
        approval_gate_fn=dummy_gate,
    )

    assert res.status == "WARN"
    assert "AI_CONFIDENCE_LOW" in res.warnings
    assert tracker.oms_called is True
    assert tracker.calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]

@pytest.mark.asyncio
async def test_risk_warn_live_approval_bypasses_early_block():
    # 7. Risk WARN + live_approval flows all the way to OperatorApprovalGate
    tracker = PipelineTracker()
    tracker.risk_status = "WARN"
    ctx = make_context(TradingMode.LIVE_APPROVAL)

    async def dummy_gate(context, intent):
        return OperatorApprovalResult(
            status="APPROVED",
            operator_name="TEST_OP",
            reason="Approved immediately",
            approval_id="APP_PIPE_WARN_RISK"
        )

    res = await run_trading_pipeline(
        ctx,
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=tracker.validator,
        approval_gate_fn=dummy_gate,
    )

    assert res.status == "WARN"
    assert "MAX_POSITION_WEIGHT_EXCEEDED" in res.warnings
    assert tracker.oms_called is True
    assert tracker.calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]

@pytest.mark.asyncio
async def test_oms_never_called_on_reject_or_expire():
    # 8. oms_submit_fn is never called when approval result is REJECTED or EXPIRED
    for status in ["REJECTED", "EXPIRED"]:
        tracker = PipelineTracker()
        ctx = make_context(TradingMode.LIVE_APPROVAL)

        async def dummy_gate(context, intent):
            return OperatorApprovalResult(
                status=status,
                reason="Rejected/Expired in test",
                approval_id="APP_PIPE_REJ"
            )

        res = await run_trading_pipeline(
            ctx,
            tracker.signal,
            tracker.qwen,
            tracker.candidate,
            tracker.oms,
            risk_guard_fn=tracker.risk,
            ai_validator_fn=tracker.validator,
            approval_gate_fn=dummy_gate,
        )

        assert res.status == "BLOCKED"
        assert res.blocked_stage == "OPERATOR_APPROVAL_GATE"
        assert tracker.oms_called is False
        assert "oms" not in tracker.calls

@pytest.mark.asyncio
async def test_live_auto_request_blocked_bypassing_oms():
    # 9. P3-09 routes live_auto through the final release gate and bypasses OMS.
    tracker = PipelineTracker()
    ctx = make_context(TradingMode.LIVE_AUTO)

    res = await run_trading_pipeline(
        ctx,
        tracker.signal,
        tracker.qwen,
        tracker.candidate,
        tracker.oms,
        risk_guard_fn=tracker.risk,
        ai_validator_fn=tracker.validator,
    )

    assert res.status == "BLOCKED"
    assert res.blocked_stage == "LIVE_AUTO_RELEASE_GATE_BLOCKED"
    assert res.live_auto_gate_result is not None
    assert "LIVE_AUTO_DISABLED" in res.live_auto_gate_result.violation_codes
    assert tracker.oms_called is False
    assert "oms" not in tracker.calls

@pytest.mark.asyncio
async def test_api_helpers_validations():
    # Create a pending approval record directly in DB
    approval_id = "APP_API_VALIDATION_TEST"
    order_intent_id = "INT_API_VALIDATION_TEST"
    
    # 10. Approving/rejecting non-PENDING request fails with ValueError
    async with get_session() as session:
        # Cleanup first
        stmt_del = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
        db_res = await session.execute(stmt_del)
        existing = db_res.scalar_one_or_none()
        if existing:
            await session.delete(existing)
            await session.commit()

        db_approval = OperatorApproval(
            approval_id=approval_id,
            order_intent_id=order_intent_id,
            client_order_id="CL_API",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=datetime.now(KST) + timedelta(minutes=5),
        )
        session.add(db_approval)
        await session.commit()

    # Approve it
    rec = await approve_operator_request(approval_id, operator_name="TEST_OP", reason="OK")
    assert rec.status == "APPROVED"

    # Approving non-PENDING (already APPROVED) fails
    with pytest.raises(ValueError) as exc:
        await approve_operator_request(approval_id, operator_name="TEST_OP_2")
    assert "not in PENDING state" in str(exc.value)

    # Rejecting non-PENDING fails
    with pytest.raises(ValueError) as exc:
        await reject_operator_request(approval_id, operator_name="TEST_OP_2")
    assert "not in PENDING state" in str(exc.value)

    # 11. Approving/rejecting an already EXPIRED request fails with ValueError
    expired_approval_id = "APP_EXPIRED_TEST"
    expired_intent_id = "INT_EXPIRED_TEST"
    async with get_session() as session:
        stmt_del = select(OperatorApproval).where(OperatorApproval.approval_id == expired_approval_id)
        db_res = await session.execute(stmt_del)
        existing = db_res.scalar_one_or_none()
        if existing:
            await session.delete(existing)
            await session.commit()

        db_approval = OperatorApproval(
            approval_id=expired_approval_id,
            order_intent_id=expired_intent_id,
            client_order_id="CL_API_EXP",
            symbol="005930",
            side="BUY",
            decision="BUY",
            quantity=10,
            price=70000.0,
            notional_value=700000.0,
            status="PENDING",
            valid_until=datetime.now(KST) - timedelta(minutes=1), # Already expired
        )
        session.add(db_approval)
        await session.commit()

    with pytest.raises(ValueError) as exc:
        await approve_operator_request(expired_approval_id, operator_name="TEST_OP")
    assert "expired" in str(exc.value).lower()

    # Database state should update status to EXPIRED
    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == expired_approval_id)
        db_res = await session.execute(stmt)
        record = db_res.scalar_one()
        assert record.status == "EXPIRED"

# 12. Alembic migration upgrade/downgrade cycle validation
TEST_DB_FILE = "./db/test_p3_temp_approval.db"
TEST_DB_URL = f"sqlite+aiosqlite:///{TEST_DB_FILE}"
TEST_SYNC_URL = f"sqlite:///{TEST_DB_FILE}"

def _run_alembic_command(cmd_args):
    import subprocess
    from pathlib import Path
    project_root = Path(__file__).resolve().parents[2]
    ini_path = project_root / "db" / "alembic.ini"
    env = os.environ.copy()
    env["DATABASE_URL"] = TEST_DB_URL
    subprocess.run(
        [".venv/Scripts/python.exe", "-m", "alembic", "-c", str(ini_path)] + cmd_args,
        env=env,
        check=True,
        capture_output=True
    )

def test_005_migration_upgrade_downgrade_cycle():
    # Cleanup file if exists
    if os.path.exists(TEST_DB_FILE):
        try:
            os.remove(TEST_DB_FILE)
        except Exception:
            pass

    try:
        # Upgrade to HEAD
        _run_alembic_command(["upgrade", "head"])

        # Check operator_approvals table exists
        engine_sync = create_engine(TEST_SYNC_URL)
        try:
            with engine_sync.connect() as conn:
                inspector = Inspector.from_engine(engine_sync)
                tables = set(inspector.get_table_names())
                assert "operator_approvals" in tables

                cols = {col["name"]: col for col in inspector.get_columns("operator_approvals")}
                assert "approval_id" in cols
                assert "order_intent_id" in cols
                assert "status" in cols
                assert cols["approval_id"]["nullable"] is False
                assert cols["order_intent_id"]["nullable"] is False

                # Verify parity
                context = MigrationContext.configure(conn)
                diff = compare_metadata(context, Base.metadata)
                actual_diff = [d for d in diff if d[1].name != "alembic_version"]
                assert len(actual_diff) == 0, f"Model-migration parity mismatch: {actual_diff}"
        finally:
            engine_sync.dispose()

        # Downgrade to 004
        _run_alembic_command(["downgrade", "004_p2_data_signals"])

        engine_sync = create_engine(TEST_SYNC_URL)
        try:
            with engine_sync.connect() as conn:
                inspector = Inspector.from_engine(engine_sync)
                tables = set(inspector.get_table_names())
                assert "operator_approvals" not in tables
        finally:
            engine_sync.dispose()

    finally:
        if os.path.exists(TEST_DB_FILE):
            try:
                os.remove(TEST_DB_FILE)
            except Exception:
                pass
