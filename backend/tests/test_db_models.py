import pytest
from datetime import datetime, date
from zoneinfo import ZoneInfo

from backend.db.base import Base
from backend.db.models.market import (
    MarketDailyPrice, ListedStockHistory, StockFactor, 
    StockFuturesDaily, IndexFuturesDaily, MarketRegime
)
from backend.db.models.portfolio import Position, PortfolioSnapshot
from backend.db.models.trade import AIDecision, Order, Execution
from backend.db.models.system import RiskEvent, AuditLog, SystemHealth


def test_base_metadata_naming_convention():
    assert Base.metadata.naming_convention["ix"] == "ix_%(column_0_label)s"
    assert Base.metadata.naming_convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"
    assert Base.metadata.naming_convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"
    assert Base.metadata.naming_convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    assert Base.metadata.naming_convention["pk"] == "pk_%(table_name)s"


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
    assert RiskEvent.__tablename__ == "risk_events"
    assert AuditLog.__tablename__ == "audit_logs"
    assert SystemHealth.__tablename__ == "system_health"


def test_model_instantiation():
    # Market
    m = MarketDailyPrice(symbol="005930", trade_date=date.today(), open=100.0, high=110.0, low=90.0, close=105.0, volume=1000)
    assert m.symbol == "005930"
    
    # Portfolio
    p = Position(symbol="005930", quantity=10, avg_price=50000.0)
    assert p.quantity == 10
    
    # Trade
    o = Order(order_intent_id="intent1", client_order_id="client1", symbol="005930", decision="BUY", quantity=10, price=50000.0, status="CREATED")
    assert o.status == "CREATED"
    
    # System
    r = RiskEvent(event_type="DRAWDOWN", severity="HIGH", message="Daily limit reached")
    assert r.severity == "HIGH"
