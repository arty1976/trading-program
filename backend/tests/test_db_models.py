import pytest
from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.exc import IntegrityError

from backend.db.base import Base
from backend.db.models import (
    MarketDailyPrice, ListedStockHistory, Order, Position, seoul_now
)

@pytest.fixture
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

@pytest.fixture
async def async_session(async_engine):
    session_factory = async_sessionmaker(
        async_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with session_factory() as session:
        yield session

def test_seoul_now():
    dt = seoul_now()
    assert isinstance(dt, datetime)
    assert dt.tzinfo == ZoneInfo("Asia/Seoul")

@pytest.mark.asyncio
async def test_market_daily_price_unique_constraint(async_session):
    date = datetime.now(ZoneInfo("Asia/Seoul"))
    price1 = MarketDailyPrice(
        symbol="005930", date=date, open=100, high=110, low=90, close=105, volume=1000
    )
    async_session.add(price1)
    await async_session.commit()
    
    price2 = MarketDailyPrice(
        symbol="005930", date=date, open=100, high=110, low=90, close=105, volume=1000
    )
    async_session.add(price2)
    with pytest.raises(IntegrityError):
        await async_session.commit()
    await async_session.rollback()

@pytest.mark.asyncio
async def test_position_unique_symbol(async_session):
    pos1 = Position(symbol="005930", quantity=10, avg_price=50000)
    async_session.add(pos1)
    await async_session.commit()
    
    pos2 = Position(symbol="005930", quantity=5, avg_price=51000)
    async_session.add(pos2)
    with pytest.raises(IntegrityError):
        await async_session.commit()
    await async_session.rollback()

@pytest.mark.asyncio
async def test_listed_stock_history_unique_symbol(async_session):
    stock1 = ListedStockHistory(symbol="005930", name="Samsung", market="KOSPI")
    async_session.add(stock1)
    await async_session.commit()
    
    stock2 = ListedStockHistory(symbol="005930", name="Samsung Electronics", market="KOSPI")
    async_session.add(stock2)
    with pytest.raises(IntegrityError):
        await async_session.commit()
    await async_session.rollback()

@pytest.mark.asyncio
async def test_order_creation_and_defaults(async_session):
    order = Order(
        order_intent_id="intent-1",
        client_order_id="client-1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=50000,
        status="CREATED"
    )
    async_session.add(order)
    await async_session.commit()
    
    assert order.id is not None
    assert order.created_at is not None
    assert order.updated_at is not None
    assert float(order.price) == 50000.0
