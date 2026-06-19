import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from unittest.mock import patch
from contextlib import asynccontextmanager
import asyncio

from backend.db.base import Base
from backend.db.models import Position, Order
from backend.execution.reconciler import (
    ExecutionReconciler,
    ReconciliationHaltedError,
)
from backend.execution.order_state_machine import OrderStatus


@pytest_asyncio.fixture
async def test_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        
    TestSession = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with TestSession() as session:
        yield session
        
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def mock_broker_adapter():
    class MockAdapter:
        def __init__(self):
            self.positions = []
            self.orders = []
            self.error = None

        async def get_positions(self):
            if self.error:
                raise self.error
            return self.positions

        async def get_open_orders(self):
            if self.error:
                raise self.error
            return self.orders
            
    return MockAdapter()


@pytest.fixture
def reconciler(mock_broker_adapter, test_session):
    def _get_session_factory():
        @asynccontextmanager
        async def _mock_get_session():
            yield test_session
        return _mock_get_session()
        
    from backend.config import Settings, settings
    values = settings.model_dump()
    values["TRADING_MODE"] = "kis_virtual"
    values["KIS_ENV"] = "virtual"
    mock_settings = Settings(_env_file=None, **values)

    with patch("backend.execution.reconciler.get_session", side_effect=_get_session_factory), \
         patch("backend.config.get_settings", return_value=mock_settings):
        yield ExecutionReconciler(broker_adapter=mock_broker_adapter)


@pytest.mark.asyncio
async def test_ensure_trading_allowed_when_not_halted(reconciler):
    reconciler._halt_trading = False
    reconciler.ensure_trading_allowed()  # Should not raise


@pytest.mark.asyncio
async def test_ensure_trading_allowed_when_halted(reconciler):
    reconciler._halt_trading = True
    with pytest.raises(ReconciliationHaltedError):
        reconciler.ensure_trading_allowed()


@pytest.mark.asyncio
async def test_reconcile_success_match(reconciler, test_session, mock_broker_adapter):
    # Add internal position
    pos = Position(symbol="005930", quantity=10, avg_price=70000.0)
    test_session.add(pos)
    
    # Add internal open order
    order = Order(
        order_intent_id="intent-1",
        client_order_id="client-1",
        symbol="000660",
        decision="BUY",
        quantity=5,
        price=100000.0,
        status=OrderStatus.SUBMITTED.value
    )
    test_session.add(order)
    await test_session.commit()
    
    # Set broker state to match
    mock_broker_adapter.positions = [{"symbol": "005930", "quantity": 10, "avg_price": 70000.0}]
    mock_broker_adapter.orders = [{"client_order_id": "client-1", "status": OrderStatus.SUBMITTED.value, "executed_quantity": 0}]
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is True
    assert reconciler.is_halted is False
    assert result.mismatched_symbols == []
    assert result.mismatched_orders == []


@pytest.mark.asyncio
async def test_reconcile_position_mismatch_internal_extra(reconciler, test_session, mock_broker_adapter):
    pos = Position(symbol="005930", quantity=10, avg_price=70000.0)
    test_session.add(pos)
    await test_session.commit()
    
    mock_broker_adapter.positions = []
    mock_broker_adapter.orders = []
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "005930" in result.mismatched_symbols


@pytest.mark.asyncio
async def test_reconcile_position_mismatch_broker_extra(reconciler, test_session, mock_broker_adapter):
    mock_broker_adapter.positions = [{"symbol": "005930", "quantity": 10, "avg_price": 70000.0}]
    mock_broker_adapter.orders = []
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "005930" in result.mismatched_symbols


@pytest.mark.asyncio
async def test_reconcile_order_mismatch_internal_extra(reconciler, test_session, mock_broker_adapter):
    order = Order(
        order_intent_id="intent-1",
        client_order_id="client-1",
        symbol="000660",
        decision="BUY",
        quantity=5,
        price=100000.0,
        status=OrderStatus.SUBMITTED.value
    )
    test_session.add(order)
    await test_session.commit()
    
    mock_broker_adapter.positions = []
    mock_broker_adapter.orders = []
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "client-1" in result.mismatched_orders


@pytest.mark.asyncio
async def test_reconcile_api_error_halts_trading(reconciler, mock_broker_adapter):
    mock_broker_adapter.error = Exception("Broker API down")
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "API error" in result.message or "unexpected error" in result.message


@pytest.mark.asyncio
async def test_reconcile_db_error_halts_trading(reconciler, mock_broker_adapter):
    mock_broker_adapter.positions = []
    mock_broker_adapter.orders = []
    
    # Patch get_internal_positions to raise an exception
    with patch.object(reconciler, "get_internal_positions", side_effect=Exception("DB connection lost")):
        result = await reconciler.reconcile()
        
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "DB error" in result.message


@pytest.mark.asyncio
async def test_run_periodic_reconciliation_handles_errors(reconciler):
    call_count = 0
    
    async def mock_reconcile():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise Exception("Unexpected periodic error")
            
    async def mock_sleep(seconds):
        if call_count >= 2:
            raise asyncio.CancelledError()
            
    with patch.object(reconciler, "reconcile", side_effect=mock_reconcile):
        with patch("backend.execution.reconciler.asyncio.sleep", side_effect=mock_sleep):
            with pytest.raises(asyncio.CancelledError):
                await reconciler.run_periodic_reconciliation(interval_seconds=10)
                
    assert call_count == 2
    assert reconciler.is_halted is True


@pytest.mark.asyncio
async def test_fetch_broker_positions_no_adapter():
    reconciler = ExecutionReconciler(broker_adapter=None)
    with pytest.raises(Exception, match="No broker adapter"):
        await reconciler.fetch_broker_positions()


@pytest.mark.asyncio
async def test_fetch_broker_orders_no_adapter():
    reconciler = ExecutionReconciler(broker_adapter=None)
    with pytest.raises(Exception, match="No broker adapter"):
        await reconciler.fetch_broker_orders()
