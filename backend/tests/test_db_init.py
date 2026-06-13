def test_db_exports():
    from backend.db import (
        Base, engine, SessionLocal, get_db, check_db_connection,
        MarketDailyPrice, ListedStockHistory, StockFactor, 
        StockFuturesDaily, IndexFuturesDaily, MarketRegime,
        Position, PortfolioSnapshot,
        AIDecision, Order, Execution, AuditLog, RiskEvent,
        SystemHealth
    )
    assert Base is not None
    assert engine is not None
    assert SessionLocal is not None
    assert get_db is not None
    assert check_db_connection is not None
    assert MarketDailyPrice is not None
    assert ListedStockHistory is not None
    assert StockFactor is not None
    assert StockFuturesDaily is not None
    assert IndexFuturesDaily is not None
    assert MarketRegime is not None
    assert Position is not None
    assert PortfolioSnapshot is not None
    assert AIDecision is not None
    assert Order is not None
    assert Execution is not None
    assert AuditLog is not None
    assert RiskEvent is not None
    assert SystemHealth is not None
