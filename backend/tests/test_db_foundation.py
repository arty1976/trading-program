import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from unittest.mock import patch
from datetime import date
from decimal import Decimal

from backend.db.base import Base
from backend.db import models
from backend.db import session as db_session
import backend.db


class TestBaseMetadata:
    def test_naming_convention(self):
        assert Base.metadata.naming_convention["ix"] == "ix_%(column_0_label)s"
        assert Base.metadata.naming_convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"
        assert Base.metadata.naming_convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"
        assert Base.metadata.naming_convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
        assert Base.metadata.naming_convention["pk"] == "pk_%(table_name)s"


class TestModels:
    def test_all_models_registered(self):
        expected_tables = {
            "market_daily_prices",
            "listed_stock_history",
            "stock_factors",
            "stock_futures_daily",
            "index_futures_daily",
            "market_regime",
            "ai_decisions",
            "orders",
            "executions",
            "positions",
            "portfolio_snapshots",
            "risk_events",
            "audit_logs",
            "system_health",
        }
        actual_tables = set(Base.metadata.tables.keys())
        assert expected_tables.issubset(actual_tables)

    def test_model_instantiation(self):
        order = models.Order(
            order_intent_id="intent_1",
            client_order_id="client_1",
            symbol="005930",
            decision="BUY",
            quantity=10,
            price=Decimal("70000.00"),
            status="CREATED"
        )
        assert order.symbol == "005930"
        assert order.quantity == 10
        
        position = models.Position(
            symbol="005930",
            quantity=10,
            avg_price=Decimal("70000.00")
        )
        assert position.symbol == "005930"


class TestDbExports:
    def test_exports(self):
        assert hasattr(backend.db, "Base")
        assert hasattr(backend.db, "get_db_session")
        assert hasattr(backend.db, "engine")
        assert hasattr(backend.db, "async_session_factory")
        assert hasattr(backend.db, "models")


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
async def test_session_factory(async_engine):
    return async_sessionmaker(
        async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )


class TestGetDbSession:
    @pytest.mark.asyncio
    async def test_success_commits(self, test_session_factory):
        with patch.object(db_session, 'async_session_factory', test_session_factory):
            async with db_session.get_db_session() as session:
                assert isinstance(session, AsyncSession)
                regime = models.MarketRegime(
                    date=date(2023, 1, 1), 
                    regime="BULL", 
                    confidence=Decimal("0.9")
                )
                session.add(regime)
            
            # Verify commit
            async with test_session_factory() as s:
                res = await s.execute(select(models.MarketRegime))
                rows = res.scalars().all()
                assert len(rows) == 1
                assert rows[0].regime == "BULL"

    @pytest.mark.asyncio
    async def test_rollback_on_generic_exception(self, test_session_factory):
        with patch.object(db_session, 'async_session_factory', test_session_factory):
            with pytest.raises(ValueError, match="Simulated generic error"):
                async with db_session.get_db_session() as session:
                    regime = models.MarketRegime(
                        date=date(2023, 1, 2), 
                        regime="BEAR", 
                        confidence=Decimal("0.8")
                    )
                    session.add(regime)
                    await session.flush()
                    raise ValueError("Simulated generic error")
            
            # Verify rollback
            async with test_session_factory() as s:
                res = await s.execute(
                    select(models.MarketRegime).where(models.MarketRegime.date == date(2023, 1, 2))
                )
                rows = res.scalars().all()
                assert len(rows) == 0

    @pytest.mark.asyncio
    async def test_rollback_on_sqlalchemy_error(self, test_session_factory):
        with patch.object(db_session, 'async_session_factory', test_session_factory):
            with pytest.raises(SQLAlchemyError):
                async with db_session.get_db_session() as session:
                    regime = models.MarketRegime(
                        date=date(2023, 1, 3), 
                        regime="NEUTRAL", 
                        confidence=Decimal("0.5")
                    )
                    session.add(regime)
                    await session.flush()
                    raise SQLAlchemyError("Simulated DB error")
            
            # Verify rollback
            async with test_session_factory() as s:
                res = await s.execute(
                    select(models.MarketRegime).where(models.MarketRegime.date == date(2023, 1, 3))
                )
                rows = res.scalars().all()
                assert len(rows) == 0
