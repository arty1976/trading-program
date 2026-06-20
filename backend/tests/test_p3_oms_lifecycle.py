"""P3-06: OMS State Machine / Order Lifecycle Contract Tests.

Tests the expanded OrderStatus enum, ID generators, persistent transitions,
idempotency, normalization, and Reconciler bypass logic.
"""

from __future__ import annotations

import os
# Force DATABASE_URL to memory sqlite to avoid ProactorEventLoop issues with postgres during import
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import pytest
import pytest_asyncio
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from backend.db.base import Base
from backend.db.models import Order, AuditLog
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.trading.pipeline import run_trading_pipeline, PipelineResult
from backend.orders.order_intent import OrderIntent
from backend.execution import (
    OrderStatus,
    OrderRecord,
    OrderStateMachine,
    OrderStateError,
    OrderManagementSystem,
    create_oms_submit_fn,
    generate_order_intent_id,
    generate_client_order_id,
    normalize_order_status,
)
from backend.execution.reconciler import ExecutionReconciler


@pytest_asyncio.fixture
async def db_session_ctx():
    """Provides a transactional sqlite in-memory session factory context."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(
        engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    @asynccontextmanager
    async def get_session():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    # Patch the database session components to force in-memory SQLite DB
    with patch("backend.db.session.engine", engine), \
         patch("backend.db.session.AsyncSessionLocal", session_factory), \
         patch("backend.db.session.async_session_factory", session_factory), \
         patch("backend.logging.audit_events.get_session", get_session), \
         patch("backend.db.session.get_session", get_session):
        yield get_session
    await engine.dispose()


# ------------------------------------------------------------------
# 1. ID Generation & Length constraints
# ------------------------------------------------------------------

def test_generate_order_intent_id():
    intent_id = generate_order_intent_id(
        strategy_id="LONG_SHORT_MOMENTUM_TREND_STRATEGY",
        symbol="005930",
        side="BUY",
        run_id="run-12345",
    )
    # Ensure it starts with OI_
    assert intent_id.startswith("OI_")
    # Ensure it's <= 50 characters (DB column limit)
    assert len(intent_id) <= 50
    # Ensure deterministic output
    intent_id_2 = generate_order_intent_id(
        strategy_id="LONG_SHORT_MOMENTUM_TREND_STRATEGY",
        symbol="005930",
        side="BUY",
        run_id="run-12345",
    )
    assert intent_id == intent_id_2


def test_generate_client_order_id():
    intent_id = "OI_20260619_LONGSHORTMOMEN_005930_BUY_ABCDE"
    client_id = generate_client_order_id(
        strategy_id="LONG_SHORT_MOMENTUM_TREND_STRATEGY",
        symbol="005930",
        side="BUY",
        intent_id=intent_id,
        rebalance_round="02",
        version="01",
        split_index="03",
    )
    # Ensure KIS-like format: YYYYMMDD_STRAT_SYMBOL_SIDE_Rxx_HASH_Vxx_Sxx
    assert "005930_B_R02_ABCDE_V01_S03" in client_id
    assert len(client_id) <= 100


# ------------------------------------------------------------------
# 2. Normalization Checks
# ------------------------------------------------------------------

def test_normalize_order_status():
    assert normalize_order_status(OrderStatus.PENDING) == OrderStatus.CREATED
    assert normalize_order_status("PENDING") == OrderStatus.CREATED
    assert normalize_order_status(OrderStatus.CANCELED) == OrderStatus.CANCELLED
    assert normalize_order_status("CANCELED") == OrderStatus.CANCELLED
    assert normalize_order_status(OrderStatus.SUBMITTED) == OrderStatus.SUBMITTED
    assert normalize_order_status("VALIDATED") == OrderStatus.VALIDATED


# ------------------------------------------------------------------
# 3. Memory Transition Rules
# ------------------------------------------------------------------

def test_valid_transitions():
    sm = OrderStateMachine()
    rec = sm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    assert rec.status == OrderStatus.CREATED

    # CREATED -> VALIDATED
    rec = sm.transition("c-1", OrderStatus.VALIDATED)
    assert rec.status == OrderStatus.VALIDATED

    # VALIDATED -> SUBMITTED
    rec = sm.transition("c-1", OrderStatus.SUBMITTED)
    assert rec.status == OrderStatus.SUBMITTED

    # SUBMITTED -> PARTIALLY_FILLED
    rec = sm.transition("c-1", OrderStatus.PARTIALLY_FILLED)
    assert rec.status == OrderStatus.PARTIALLY_FILLED

    # PARTIALLY_FILLED -> CANCEL_REQUESTED
    rec = sm.transition("c-1", OrderStatus.CANCEL_REQUESTED)
    assert rec.status == OrderStatus.CANCEL_REQUESTED

    # CANCEL_REQUESTED -> CANCELLED
    rec = sm.transition("c-1", OrderStatus.CANCELLED)
    assert rec.status == OrderStatus.CANCELLED


def test_invalid_transitions():
    sm = OrderStateMachine()
    sm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")

    # CREATED -> SUBMITTED is invalid (must go through VALIDATED)
    with pytest.raises(OrderStateError, match="Invalid state transition"):
        sm.transition("c-1", OrderStatus.SUBMITTED)


def test_terminal_state_frozen():
    sm = OrderStateMachine()
    sm.create_order(order_intent_id="intent-1", symbol="005930", client_order_id="c-1")
    sm.transition("c-1", OrderStatus.VALIDATED)
    sm.transition("c-1", OrderStatus.REJECTED)  # Terminal

    with pytest.raises(OrderStateError, match="Invalid state transition"):
        sm.transition("c-1", OrderStatus.SUBMITTED)


# ------------------------------------------------------------------
# 4. DB Persistent Transitions & Idempotency
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_persistent_transitions(db_session_ctx):
    sm = OrderStateMachine()
    with patch("backend.db.session.get_session", db_session_ctx):
        # 1. Create persistent
        rec = await sm.create_order_persistent(
            order_intent_id="intent-db-1",
            symbol="005930",
            client_order_id="c-db-1",
            decision="BUY",
            quantity=100,
            price=70000.0,
        )
        assert rec.status == OrderStatus.CREATED

        # Verify DB status
        async with db_session_ctx() as session:
            db_ord = await session.scalar(select(Order).where(Order.client_order_id == "c-db-1"))
            assert db_ord is not None
            assert db_ord.status == "CREATED"

        # 2. Transition persistent
        rec = await sm.transition_persistent(
            client_order_id="c-db-1",
            new_status=OrderStatus.VALIDATED,
            expected_current_status=OrderStatus.CREATED,
        )
        assert rec.status == OrderStatus.VALIDATED

        # Verify DB status & AuditLog
        async with db_session_ctx() as session:
            db_ord = await session.scalar(select(Order).where(Order.client_order_id == "c-db-1"))
            assert db_ord.status == "VALIDATED"

            # Check that an AuditLog was generated
            audit = await session.scalar(
                select(AuditLog).where(AuditLog.entity_id == "c-db-1").order_by(AuditLog.id.desc())
            )
            assert audit is not None
            assert audit.action == "ORDER_STATUS_CHANGED"
            assert audit.details["new_status"] == "VALIDATED"


@pytest.mark.asyncio
async def test_persistent_idempotency_violation(db_session_ctx):
    sm = OrderStateMachine()
    with patch("backend.db.session.get_session", db_session_ctx):
        await sm.create_order_persistent(
            order_intent_id="intent-dup",
            symbol="005930",
            client_order_id="c-dup-1",
        )

        # Same intent_id with different client_order_id must be blocked
        with pytest.raises(OrderStateError, match="already has client order"):
            await sm.create_order_persistent(
                order_intent_id="intent-dup",
                symbol="005930",
                client_order_id="c-dup-2",
            )


# ------------------------------------------------------------------
# 5. OMS Submission lifecycle (submit_order_intent)
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_oms_submit_order_intent(db_session_ctx):
    sm = OrderStateMachine()
    oms = OrderManagementSystem(state_machine=sm)

    context = TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 19),
        trading_mode=TradingMode.DRY_RUN,
        portfolio_snapshot={"cash": 10000000, "total_equity": 10000000},
        account_snapshot={},
        market_snapshot={},
        market_data={"close_price": 70000.0},
        source="test",
        run_id="run-test",
        strategy_id="MOMENTUM",
    )

    intent = OrderIntent(
        symbol="005930",
        side="BUY",
        decision="BUY",
        quantity=10,
        price=70000,
        notional_value=700000,
        order_value=700000,
        target_weight=0.1,
        max_order_value=1000000,
        order_reason="AI buy signal",
        run_id="run-test",
        strategy_id="MOMENTUM",
    )

    with patch("backend.db.session.get_session", db_session_ctx):
        # Submit intent (runs CREATED -> VALIDATED -> SUBMITTED)
        record = await oms.submit_order_intent(context, intent)
        assert record.status == OrderStatus.SUBMITTED
        assert record.client_order_id is not None

        # Verify persistent status in DB is SUBMITTED
        async with db_session_ctx() as session:
            db_ord = await session.scalar(select(Order).where(Order.order_intent_id == record.order_intent_id))
            assert db_ord is not None
            assert db_ord.status == "SUBMITTED"

            # Check audit logs (CREATED -> VALIDATED and VALIDATED -> SUBMITTED)
            audits = (await session.execute(
                select(AuditLog).where(AuditLog.entity_id == record.client_order_id)
            )).scalars().all()
            assert len(audits) >= 2


# ------------------------------------------------------------------
# 6. Reconciler Open status and offline mode bypass
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_reconciler_offline_mode_bypass(db_session_ctx):
    reconciler = ExecutionReconciler(broker_adapter=None)

    # In dry_run/paper_trading, reconciler bypasses broker call
    with patch("backend.db.session.get_session", db_session_ctx):
        with patch("backend.config.get_settings") as mock_settings:
            mock_settings.return_value.TRADING_MODE = "dry_run"

            res = await reconciler.reconcile()
            assert res.is_matched is True
            assert reconciler.is_halted is False
            assert "Skipped broker reconciliation" in res.message


@pytest.mark.asyncio
async def test_reconciler_get_open_orders(db_session_ctx):
    reconciler = ExecutionReconciler(broker_adapter=None)

    # Insert orders with active and terminal statuses
    async with db_session_ctx() as session:
        session.add(Order(order_intent_id="i-1", client_order_id="c-1", symbol="005930", decision="BUY", quantity=10, price=70000, status="CREATED"))
        session.add(Order(order_intent_id="i-2", client_order_id="c-2", symbol="005930", decision="BUY", quantity=10, price=70000, status="VALIDATED"))
        session.add(Order(order_intent_id="i-3", client_order_id="c-3", symbol="005930", decision="BUY", quantity=10, price=70000, status="SUBMITTED"))
        session.add(Order(order_intent_id="i-4", client_order_id="c-4", symbol="005930", decision="BUY", quantity=10, price=70000, status="FILLED")) # terminal
        session.add(Order(order_intent_id="i-5", client_order_id="c-5", symbol="005930", decision="BUY", quantity=10, price=70000, status="CANCELLED")) # terminal
        await session.commit()

    async with db_session_ctx() as session:
        open_orders = await reconciler.get_internal_open_orders(session)
        # Should collect c-1, c-2, c-3
        assert len(open_orders) == 3
        open_ids = {o.client_order_id for o in open_orders}
        assert open_ids == {"c-1", "c-2", "c-3"}


# ------------------------------------------------------------------
# 7. Pipeline Integration
# ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pipeline_oms_integration(db_session_ctx):
    # Setup mock stages
    signal_mock = AsyncMock(return_value="BUY_SIGNAL")
    valid_until = datetime.now(ZoneInfo("Asia/Seoul")) + timedelta(minutes=10)
    qwen_mock = AsyncMock(return_value={
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.9,
        "target_weight": 0.1,
        "max_order_value": 1000000,
        "valid_until": valid_until.isoformat(),
        "reason_codes": ["POSITIVE_60D_MOMENTUM"],
        "risk_notes": ["POSITION_WEIGHT_BELOW_LIMIT"],
        "invalidate_if": ["PRICE_CHANGE_BELOW_THRESHOLD"],
    })
    
    # Mock Candidate Order Builder returns a dict (or intent dict)
    candidate_mock = AsyncMock(return_value={
        "symbol": "005930",
        "side": "BUY",
        "decision": "BUY",
        "quantity": 10,
        "price": 70000,
        "order_value": 700000,
        "target_weight": 0.1,
        "max_order_value": 1000000,
        "strategy_id": "MOMENTUM",
        "run_id": "run-test",
    })

    # Instantiate real OMS & create submit wrapper
    oms = OrderManagementSystem()
    oms_submit = create_oms_submit_fn(oms)

    context = TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 19),
        trading_mode=TradingMode.DRY_RUN,
        portfolio_snapshot={"cash": 10000000, "total_equity": 10000000},
        account_snapshot={},
        market_snapshot={"avg_trading_value_20d": 1000000000.0},
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-19",
            "open_price": 70000.0,
            "high_price": 71000.0,
            "low_price": 69000.0,
            "close_price": 70000.0,
            "volume": 100000,
        },
        source="test",
        run_id="run-test",
        strategy_id="MOMENTUM",
    )

    with patch("backend.db.session.get_session", db_session_ctx):
        res = await run_trading_pipeline(
            context=context,
            signal_engine_fn=signal_mock,
            qwen_decision_fn=qwen_mock,
            candidate_order_fn=candidate_mock,
            oms_submit_fn=oms_submit,
        )

        assert res.status == "PASS"
        assert res.order_record is not None
        assert res.order_record.status == OrderStatus.SUBMITTED
        today_kst = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d")
        assert res.order_record.client_order_id.startswith(
            f"{today_kst}_MOMENTUM_005930_B_"
        )
