import pytest
import pytest_asyncio
from datetime import datetime, timezone, date
from decimal import Decimal

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError

from backend.db.base import Base
from backend.db import models
from backend.db.models import (
    MarketDailyPrice, Order, Execution, Position, PortfolioSnapshot, RiskEvent
)


@pytest_asyncio.fixture
async def async_engine():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def async_session(async_engine):
    session_factory = async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session


@pytest.mark.asyncio
async def test_market_daily_price_creation(async_session):
    price = MarketDailyPrice(
        symbol="005930",
        date=date(2023, 10, 1),
        open=Decimal("70000.00"),
        high=Decimal("71000.00"),
        low=Decimal("69000.00"),
        close=Decimal("70500.00"),
        volume=1000000
    )
    async_session.add(price)
    await async_session.commit()
    
    assert price.id is not None
    assert price.symbol == "005930"


@pytest.mark.asyncio
async def test_order_unique_client_order_id(async_session):
    order1 = Order(
        order_intent_id="intent1",
        client_order_id="unique_client_1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=Decimal("70000.00"),
        status="CREATED",
        created_at=datetime.now(timezone.utc)
    )
    async_session.add(order1)
    await async_session.commit()
    
    order2 = Order(
        order_intent_id="intent2",
        client_order_id="unique_client_1",
        symbol="000660",
        decision="SELL",
        quantity=5,
        price=Decimal("100000.00"),
        status="CREATED",
        created_at=datetime.now(timezone.utc)
    )
    async_session.add(order2)
    with pytest.raises(IntegrityError):
        await async_session.commit()


@pytest.mark.asyncio
async def test_position_unique_symbol(async_session):
    pos1 = Position(
        symbol="005930",
        quantity=10,
        avg_price=Decimal("70000.00"),
        updated_at=datetime.now(timezone.utc)
    )
    async_session.add(pos1)
    await async_session.commit()
    
    pos2 = Position(
        symbol="005930",
        quantity=5,
        avg_price=Decimal("71000.00"),
        updated_at=datetime.now(timezone.utc)
    )
    async_session.add(pos2)
    with pytest.raises(IntegrityError):
        await async_session.commit()


@pytest.mark.asyncio
async def test_execution_creation(async_session):
    execution = Execution(
        client_order_id="client_123",
        execution_id="exec_456",
        quantity=10,
        price=Decimal("70000.00"),
        executed_at=datetime.now(timezone.utc)
    )
    async_session.add(execution)
    await async_session.commit()
    
    assert execution.id is not None
    assert execution.execution_id == "exec_456"


@pytest.mark.asyncio
async def test_portfolio_snapshot_creation(async_session):
    snapshot = PortfolioSnapshot(
        total_assets=Decimal("10000000.00"),
        cash_balance=Decimal("5000000.00"),
        created_at=datetime.now(timezone.utc)
    )
    async_session.add(snapshot)
    await async_session.commit()
    
    assert snapshot.id is not None
    assert snapshot.total_assets == Decimal("10000000.00")


@pytest.mark.asyncio
async def test_risk_event_json_details(async_session):
    event = RiskEvent(
        event_type="DAILY_LOSS_LIMIT_BREACH",
        details={"loss_pct": -0.05, "limit": -0.02},
        created_at=datetime.now(timezone.utc)
    )
    async_session.add(event)
    await async_session.commit()
    
    assert event.details["loss_pct"] == -0.05
