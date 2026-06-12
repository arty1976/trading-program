import pytest
import pytest_asyncio
from datetime import datetime, date
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from backend.db.base import Base
from backend.db.models.market import (
    MarketDailyPrice, ListedStockHistory, StockFactor, 
    StockFuturesDaily, IndexFuturesDaily, MarketRegime
)
from backend.db.models.trade import AIDecision, Order, Execution
from backend.db.models.portfolio import Position, PortfolioSnapshot
from backend.db.models.system import RiskEvent, AuditLog, SystemHealth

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
async def db_session(async_engine):
    session_factory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session

@pytest.mark.asyncio
async def test_all_tables_created():
    expected_tables = {
        "market_daily_prices", "listed_stock_history", "stock_factors",
        "stock_futures_daily", "index_futures_daily", "market_regime",
        "ai_decisions", "orders", "executions",
        "positions", "portfolio_snapshots",
        "risk_events", "audit_logs", "system_health"
    }
    assert expected_tables.issubset(set(Base.metadata.tables.keys()))

@pytest.mark.asyncio
async def test_market_daily_price_crud(db_session):
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    today = date.today()
    price = MarketDailyPrice(
        symbol="005930",
        date=today,
        open=70000.0,
        high=71000.0,
        low=69000.0,
        close=70500.0,
        volume=1000000,
        created_at=now
    )
    db_session.add(price)
    await db_session.commit()
    
    result = await db_session.execute(select(MarketDailyPrice).where(MarketDailyPrice.symbol == "005930"))
    fetched = result.scalar_one()
    assert fetched.symbol == "005930"
    assert fetched.volume == 1000000

@pytest.mark.asyncio
async def test_order_unique_client_order_id(db_session):
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    order1 = Order(
        order_intent_id="intent_1",
        client_order_id="client_1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=70000.0,
        status="CREATED",
        created_at=now,
        updated_at=now
    )
    db_session.add(order1)
    await db_session.commit()

    order2 = Order(
        order_intent_id="intent_2",
        client_order_id="client_1",
        symbol="000000",
        decision="SELL",
        quantity=5,
        price=1000.0,
        status="CREATED",
        created_at=now,
        updated_at=now
    )
    db_session.add(order2)
    with pytest.raises(Exception):
        await db_session.commit()
        
@pytest.mark.asyncio
async def test_position_crud(db_session):
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    pos = Position(
        symbol="005930",
        quantity=100,
        avg_price=70000.0,
        last_updated=now,
        created_at=now
    )
    db_session.add(pos)
    await db_session.commit()
    
    result = await db_session.execute(select(Position).where(Position.symbol == "005930"))
    fetched = result.scalar_one()
    assert fetched.quantity == 100
