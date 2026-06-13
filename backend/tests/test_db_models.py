import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import select, inspect
from sqlalchemy.exc import IntegrityError
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.db.base import Base
from backend.db.models import (
    Position, Order, Execution, AuditLog, RiskEvent,
    MarketDailyPrice, ListedStockHistory, StockFactor, 
    StockFuturesDaily, IndexFuturesDaily, MarketRegime,
    PortfolioSnapshot, AIDecision, SystemHealth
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
async def db_session(async_engine):
    session_factory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session

@pytest.mark.asyncio
async def test_create_p1_tables(async_engine):
    def get_tables(conn):
        inspector = inspect(conn)
        return inspector.get_table_names()
    
    async with async_engine.connect() as conn:
        tables = await conn.run_sync(get_tables)
        
    expected_tables = [
        "positions", "orders", "executions", "audit_logs", "risk_events",
        "market_daily_prices", "listed_stock_history", "stock_factors",
        "stock_futures_daily", "index_futures_daily", "market_regime",
        "portfolio_snapshots", "ai_decisions", "system_health"
    ]
    for table in expected_tables:
        assert table in tables, f"Table {table} not found in database"

@pytest.mark.asyncio
async def test_insert_and_query_order(db_session):
    order = Order(
        order_intent_id="intent-123",
        client_order_id="client-123",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=70000.0,
        status="PENDING",
        created_at=datetime.now(ZoneInfo("Asia/Seoul")),
        updated_at=datetime.now(ZoneInfo("Asia/Seoul"))
    )
    db_session.add(order)
    await db_session.commit()
    
    stmt = select(Order).where(Order.client_order_id == "client-123")
    result = await db_session.execute(stmt)
    fetched = result.scalar_one()
    
    assert fetched.symbol == "005930"
    assert fetched.quantity == 10
    assert fetched.status == "PENDING"

@pytest.mark.asyncio
async def test_insert_and_query_risk_event(db_session):
    event = RiskEvent(
        timestamp=datetime.now(ZoneInfo("Asia/Seoul")),
        event_type="DAILY_LOSS_LIMIT",
        severity="CRITICAL",
        description="Daily loss limit breached",
        symbol="005930",
        kill_switch_triggered=True,
        details={"loss": -0.05}
    )
    db_session.add(event)
    await db_session.commit()
    
    stmt = select(RiskEvent).where(RiskEvent.event_type == "DAILY_LOSS_LIMIT")
    result = await db_session.execute(stmt)
    fetched = result.scalar_one()
    
    assert fetched.severity == "CRITICAL"
    assert fetched.kill_switch_triggered is True

@pytest.mark.asyncio
async def test_insert_and_query_audit_log(db_session):
    log = AuditLog(
        timestamp=datetime.now(ZoneInfo("Asia/Seoul")),
        action="ORDER_CREATED",
        entity_type="Order",
        entity_id="client-123",
        details={"symbol": "005930"}
    )
    db_session.add(log)
    await db_session.commit()
    
    stmt = select(AuditLog).where(AuditLog.entity_id == "client-123")
    result = await db_session.execute(stmt)
    fetched = result.scalar_one()
    
    assert fetched.action == "ORDER_CREATED"
    assert fetched.details["symbol"] == "005930"

@pytest.mark.asyncio
async def test_position_unique_constraint(db_session):
    pos1 = Position(
        symbol="005930",
        quantity=10,
        avg_price=70000.0,
        created_at=datetime.now(ZoneInfo("Asia/Seoul")),
        last_updated=datetime.now(ZoneInfo("Asia/Seoul"))
    )
    db_session.add(pos1)
    await db_session.commit()
    
    pos2 = Position(
        symbol="005930",
        quantity=5,
        avg_price=71000.0,
        created_at=datetime.now(ZoneInfo("Asia/Seoul")),
        last_updated=datetime.now(ZoneInfo("Asia/Seoul"))
    )
    db_session.add(pos2)
    
    with pytest.raises(IntegrityError):
        await db_session.commit()
