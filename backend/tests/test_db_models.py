import pytest
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from zoneinfo import ZoneInfo

from backend.db.base import Base
from backend.db.models import (
    MarketDailyPrice, ListedStockHistory, StockFactor, 
    StockFuturesDaily, IndexFuturesDaily, MarketRegime,
    Position, PortfolioSnapshot,
    AIDecision, Order, Execution, AuditLog, RiskEvent,
    SystemHealth
)

@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with TestingSessionLocal() as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()

def test_table_names():
    assert MarketDailyPrice.__tablename__ == "market_daily_prices"
    assert ListedStockHistory.__tablename__ == "listed_stock_history"
    assert StockFactor.__tablename__ == "stock_factors"
    assert StockFuturesDaily.__tablename__ == "stock_futures_daily"
    assert IndexFuturesDaily.__tablename__ == "index_futures_daily"
    assert MarketRegime.__tablename__ == "market_regime"
    assert Position.__tablename__ == "positions"
    assert PortfolioSnapshot.__tablename__ == "portfolio_snapshots"
    assert AIDecision.__tablename__ == "ai_decisions"
    assert Order.__tablename__ == "orders"
    assert Execution.__tablename__ == "executions"
    assert AuditLog.__tablename__ == "audit_logs"
    assert RiskEvent.__tablename__ == "risk_events"
    assert SystemHealth.__tablename__ == "system_health"

def test_market_daily_price_creation(db_session):
    price = MarketDailyPrice(
        symbol="005930",
        trade_date=date(2023, 1, 1),
        open_price=100.0,
        high_price=110.0,
        low_price=90.0,
        close_price=105.0,
        volume=1000
    )
    db_session.add(price)
    db_session.commit()
    db_session.refresh(price)
    assert price.id is not None
    assert price.symbol == "005930"
    assert price.volume == 1000

def test_position_unique_symbol(db_session):
    pos1 = Position(symbol="005930", quantity=10, avg_price=100.0)
    db_session.add(pos1)
    db_session.commit()
    
    pos2 = Position(symbol="005930", quantity=5, avg_price=110.0)
    db_session.add(pos2)
    with pytest.raises(Exception): # IntegrityError
        db_session.commit()
    db_session.rollback()

def test_order_creation(db_session):
    order = Order(
        order_intent_id="intent_1",
        client_order_id="client_1",
        symbol="005930",
        decision="BUY",
        quantity=10,
        price=100.0,
        status="CREATED"
    )
    db_session.add(order)
    db_session.commit()
    db_session.refresh(order)
    assert order.id is not None
    assert order.status == "CREATED"

def test_system_health_json_details(db_session):
    health = SystemHealth(
        process_status="OK",
        db_status="OK",
        api_status="OK",
        details={"cpu": 50.5, "memory": "1GB"}
    )
    db_session.add(health)
    db_session.commit()
    db_session.refresh(health)
    assert health.details["cpu"] == 50.5
    
def test_all_tables_created(db_session):
    engine = db_session.get_bind()
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    
    expected_tables = [
        "market_daily_prices", "listed_stock_history", "stock_factors",
        "stock_futures_daily", "index_futures_daily", "market_regime",
        "positions", "portfolio_snapshots",
        "ai_decisions", "orders", "executions", "audit_logs", "risk_events",
        "system_health"
    ]
    for table in expected_tables:
        assert table in tables
