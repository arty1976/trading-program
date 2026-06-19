import pytest
import asyncio
from unittest.mock import patch
from contextlib import asynccontextmanager
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from backend.execution.reconciler import (
    ExecutionReconciler,
    ReconciliationHaltedError,
)
from backend.db.base import Base
from backend.db.models import Position, Order
from backend.execution.order_state_machine import OrderStatus


@pytest.fixture(autouse=True)
def mock_trading_mode_kis_virtual():
    from backend.config import Settings, settings
    values = settings.model_dump()
    values["TRADING_MODE"] = "kis_virtual"
    values["KIS_ENV"] = "virtual"
    mock_settings = Settings(_env_file=None, **values)
    with patch("backend.config.get_settings", return_value=mock_settings):
        yield


class MockBrokerAdapter:
    def __init__(self, positions=None, orders=None, pos_exc=None, ord_exc=None):
        self.positions = positions or []
        self.orders = orders or []
        self.pos_exc = pos_exc
        self.ord_exc = ord_exc

    async def get_positions(self):
        if self.pos_exc:
            raise self.pos_exc
        return self.positions

    async def get_open_orders(self):
        if self.ord_exc:
            raise self.ord_exc
        return self.orders


import pytest_asyncio

@pytest_asyncio.fixture
async def async_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    
    async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    
    async with async_session_factory() as session:
        yield session
        
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


def test_ensure_trading_allowed_not_halted():
    reconciler = ExecutionReconciler(broker_adapter=MockBrokerAdapter())
    reconciler.ensure_trading_allowed()
    assert reconciler.is_halted is False


def test_ensure_trading_allowed_halted():
    reconciler = ExecutionReconciler()
    reconciler._halt_trading = True
    with pytest.raises(ReconciliationHaltedError):
        reconciler.ensure_trading_allowed()


@pytest.mark.asyncio
async def test_reconcile_matching_states(async_session):
    pos = Position(symbol="005930", quantity=10, avg_price=70000.0)
    order = Order(
        order_intent_id="intent-1",
        client_order_id="client-1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=70000.0,
        status=OrderStatus.SUBMITTED.value
    )
    async_session.add_all([pos, order])
    await async_session.commit()

    adapter = MockBrokerAdapter(
        positions=[{"symbol": "005930", "quantity": 10, "avg_price": 70000.0}],
        orders=[{"client_order_id": "client-1", "status": OrderStatus.SUBMITTED.value, "executed_quantity": 0}]
    )
    
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    @asynccontextmanager
    async def mock_get_session():
        yield async_session
        
    with patch("backend.execution.reconciler.get_session", side_effect=mock_get_session):
        result = await reconciler.reconcile()
        
    assert result.is_matched is True
    assert reconciler.is_halted is False
    assert result.mismatched_symbols == []
    assert result.mismatched_orders == []


@pytest.mark.asyncio
async def test_reconcile_mismatched_positions(async_session):
    pos = Position(symbol="005930", quantity=10, avg_price=70000.0)
    async_session.add(pos)
    await async_session.commit()

    adapter = MockBrokerAdapter(
        positions=[{"symbol": "005930", "quantity": 5, "avg_price": 70000.0}],
        orders=[]
    )
    
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    @asynccontextmanager
    async def mock_get_session():
        yield async_session
        
    with patch("backend.execution.reconciler.get_session", side_effect=mock_get_session):
        result = await reconciler.reconcile()
        
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "005930" in result.mismatched_symbols


@pytest.mark.asyncio
async def test_reconcile_mismatched_orders(async_session):
    order = Order(
        order_intent_id="intent-1",
        client_order_id="client-1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=70000.0,
        status=OrderStatus.SUBMITTED.value
    )
    async_session.add(order)
    await async_session.commit()

    adapter = MockBrokerAdapter(
        positions=[],
        orders=[{"client_order_id": "client-1", "status": OrderStatus.FILLED.value, "executed_quantity": 10}]
    )
    
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    @asynccontextmanager
    async def mock_get_session():
        yield async_session
        
    with patch("backend.execution.reconciler.get_session", side_effect=mock_get_session):
        result = await reconciler.reconcile()
        
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "client-1" in result.mismatched_orders


@pytest.mark.asyncio
async def test_reconcile_api_error_fail_closed(async_session):
    adapter = MockBrokerAdapter(pos_exc=Exception("Broker API down"))
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    result = await reconciler.reconcile()
    
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "API error" in result.message


@pytest.mark.asyncio
async def test_reconcile_db_error_fail_closed(async_session):
    adapter = MockBrokerAdapter(positions=[], orders=[])
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    @asynccontextmanager
    async def mock_get_session():
        raise Exception("DB connection lost")
        yield async_session
        
    with patch("backend.execution.reconciler.get_session", side_effect=mock_get_session):
        result = await reconciler.reconcile()
        
    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "DB error" in result.message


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


@pytest.mark.asyncio
async def test_run_periodic_reconciliation_handles_exceptions():
    adapter = MockBrokerAdapter(pos_exc=Exception("API Error"))
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    
    call_count = 0
    async def mock_sleep(seconds):
        nonlocal call_count
        call_count += 1
        if call_count >= 1:
            raise asyncio.CancelledError()
            
    with patch("backend.execution.reconciler.asyncio.sleep", side_effect=mock_sleep):
        with pytest.raises(asyncio.CancelledError):
            await reconciler.run_periodic_reconciliation(interval_seconds=1)
            
    assert reconciler.is_halted is True
