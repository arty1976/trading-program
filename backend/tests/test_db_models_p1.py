import pytest
import pytest_asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from decimal import Decimal

from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from backend.db.base import Base
from backend.db.models.portfolio import Position, PortfolioSnapshot
from backend.db.models.trade import AIDecision, Order, Execution, AuditLog, RiskEvent

@pytest_asyncio.fixture
async def async_session():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
        
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()

@pytest.mark.asyncio
async def test_position_model(async_session):
    pos = Position(
        symbol="005930",
        quantity=10,
        avg_price=Decimal("70000.0000"),
        current_price=Decimal("71000.0000"),
        unrealized_pnl=Decimal("10000.0000")
    )
    async_session.add(pos)
    await async_session.commit()
    
    result = await async_session.get(Position, pos.id)
    assert result.symbol == "005930"
    assert result.quantity == 10

@pytest.mark.asyncio
async def test_order_model(async_session):
    order = Order(
        order_intent_id="intent-123",
        client_order_id="client-123",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=Decimal("70000.0000"),
        status="PENDING"
    )
    async_session.add(order)
    await async_session.commit()
    
    result = await async_session.get(Order, order.id)
    assert result.client_order_id == "client-123"

@pytest.mark.asyncio
async def test_execution_model(async_session):
    exec_ = Execution(
        execution_id="exec-123",
        client_order_id="client-123",
        symbol="005930",
        executed_quantity=10,
        executed_price=Decimal("70000.0000"),
        executed_at=datetime.now(ZoneInfo("Asia/Seoul"))
    )
    async_session.add(exec_)
    await async_session.commit()
    
    result = await async_session.get(Execution, exec_.id)
    assert result.execution_id == "exec-123"

@pytest.mark.asyncio
async def test_audit_log_model(async_session):
    log = AuditLog(
        action="ORDER_CREATED",
        entity_type="Order",
        entity_id="client-123",
        details={"foo": "bar"}
    )
    async_session.add(log)
    await async_session.commit()
    
    result = await async_session.get(AuditLog, log.id)
    assert result.action == "ORDER_CREATED"

@pytest.mark.asyncio
async def test_risk_event_model(async_session):
    event = RiskEvent(
        event_type="DAILY_LOSS_LIMIT_BREACH",
        severity="CRITICAL",
        description="Daily loss exceeded",
        symbol="005930",
        kill_switch_triggered=True,
        details={"loss": -0.05}
    )
    async_session.add(event)
    await async_session.commit()
    
    result = await async_session.get(RiskEvent, event.id)
    assert event.event_type == "DAILY_LOSS_LIMIT_BREACH"
    assert result.kill_switch_triggered is True

@pytest.mark.asyncio
async def test_portfolio_snapshot_model(async_session):
    snap = PortfolioSnapshot(
        snapshot_date=datetime.now(ZoneInfo("Asia/Seoul")),
        total_asset=Decimal("10000000.0000"),
        cash_balance=Decimal("5000000.0000"),
        stock_value=Decimal("5000000.0000"),
        cash_ratio=Decimal("0.5000")
    )
    async_session.add(snap)
    await async_session.commit()
    assert snap.id is not None

@pytest.mark.asyncio
async def test_ai_decision_model(async_session):
    dec = AIDecision(
        decision_id="dec-123",
        symbol="005930",
        decision_type="BUY",
        raw_response={"reason": "good"},
        validator_status="VALID"
    )
    async_session.add(dec)
    await async_session.commit()
    assert dec.id is not None
