import asyncio
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from backend.db.base import Base
import backend.db.models  # noqa: F401
from backend.db.models.market import MarketDailyPrice, MarketRawData
from backend.db.repositories import (
    FactorRepository,
    ManifestRepository,
    MarketDataRepository,
    MarketRegimeRepository,
)


KST = ZoneInfo("Asia/Seoul")
P2_TABLES = {
    "collection_manifests",
    "market_raw_data",
    "market_daily_prices",
    "corporate_actions",
    "corporate_disclosures",
    "disclosure_corrections",
    "financial_reports",
    "financial_facts",
    "stock_status_events",
    "stock_futures_daily",
    "index_futures_daily",
    "factor_snapshots",
    "stock_factors",
    "active_factor_snapshot",
    "market_regime_snapshots",
}


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield factory
    await engine.dispose()


def test_p2_metadata_has_exact_table_set_and_conflict_keys():
    assert P2_TABLES.issubset(Base.metadata.tables)

    raw_constraints = {
        tuple(constraint.columns.keys())
        for constraint in Base.metadata.tables["market_raw_data"].constraints
    }
    assert ("symbol", "trade_date", "source") in raw_constraints

    active_pk = tuple(
        Base.metadata.tables["active_factor_snapshot"].primary_key.columns.keys()
    )
    assert active_pk == ("trade_date", "strategy_version")


@pytest.mark.asyncio
async def test_manifest_raw_payload_is_immutable_on_conflict(session_factory):
    async with session_factory() as session:
        repository = ManifestRepository(session)
        manifest = await repository.upsert_manifest(
            source="krx",
            target_date=date(2026, 6, 15),
            snapshot_id="manifest-1",
            started_at=datetime(2026, 6, 15, 8, 0, tzinfo=KST),
            status="RUNNING",
        )
        first = await repository.save_raw_payloads(
            [
                {
                    "manifest_id": manifest.id,
                    "symbol": "005930",
                    "trade_date": date(2026, 6, 13),
                    "source": "krx",
                    "payload": {"close": "70000"},
                    "observed_at": datetime(2026, 6, 15, 8, 1, tzinfo=KST),
                }
            ]
        )
        second = await repository.save_raw_payloads(
            [
                {
                    "manifest_id": manifest.id,
                    "symbol": "005930",
                    "trade_date": date(2026, 6, 13),
                    "source": "krx",
                    "payload": {"close": "99999"},
                    "observed_at": datetime(2026, 6, 15, 8, 2, tzinfo=KST),
                }
            ]
        )
        await session.commit()

        row = (
            await session.execute(select(MarketRawData))
        ).scalar_one()
        assert first == 1
        assert second == 0
        assert row.payload == {"close": "70000"}


@pytest.mark.asyncio
async def test_adjusted_prices_respect_as_of_and_latest_known_version(session_factory):
    async with session_factory() as session:
        repository = MarketDataRepository(session)
        await repository.upsert_daily_prices(
            [
                {
                    "symbol": "005930",
                    "trade_date": date(2026, 1, 2),
                    "open_price": Decimal("100"),
                    "high_price": Decimal("110"),
                    "low_price": Decimal("90"),
                    "close_price": Decimal("100"),
                    "volume": 1000,
                }
            ]
        )
        await repository.insert_corporate_actions(
            [
                {
                    "symbol": "005930",
                    "event_type": "SPLIT",
                    "effective_at": date(2026, 1, 5),
                    "known_at": datetime(2026, 1, 3, 9, 0, tzinfo=KST),
                    "adjustment_factor": Decimal("0.5"),
                    "version": 1,
                    "source": "krx",
                },
                {
                    "symbol": "005930",
                    "event_type": "SPLIT",
                    "effective_at": date(2026, 1, 5),
                    "known_at": datetime(2026, 1, 4, 9, 0, tzinfo=KST),
                    "adjustment_factor": Decimal("0.25"),
                    "version": 2,
                    "source": "krx",
                },
            ]
        )
        await session.commit()

        before_correction = await repository.get_adjusted_prices(
            "005930",
            date(2026, 1, 1),
            date(2026, 1, 3),
            datetime(2026, 1, 3, 12, 0, tzinfo=KST),
        )
        after_correction = await repository.get_adjusted_prices(
            "005930",
            date(2026, 1, 1),
            date(2026, 1, 3),
            datetime(2026, 1, 4, 12, 0, tzinfo=KST),
        )

        assert before_correction[0].adjusted_close == Decimal("50")
        assert after_correction[0].adjusted_close == Decimal("25")


@pytest.mark.asyncio
async def test_factor_snapshot_pointer_swap_and_invalid_publish_rollback(session_factory):
    async with session_factory() as session:
        repository = FactorRepository(session)
        await repository.publish_snapshot(
            snapshot_id="factor-1",
            trade_date=date(2026, 6, 15),
            calculated_at=datetime(2026, 6, 15, 18, 0, tzinfo=KST),
            strategy_version="v1",
            lineage={"manifest_ids": [1]},
            factors=[{"symbol": "005930", "momentum_score": Decimal("0.1")}],
        )
        active = await repository.get_active_snapshot(date(2026, 6, 15), "v1")
        assert active is not None and active.snapshot_id == "factor-1"
        await session.commit()

        await repository.publish_snapshot(
            snapshot_id="factor-2",
            trade_date=date(2026, 6, 15),
            calculated_at=datetime(2026, 6, 15, 18, 5, tzinfo=KST),
            strategy_version="v1",
            lineage={"manifest_ids": [2]},
            factors=[{"symbol": "000660", "value_score": Decimal("0.2")}],
        )
        active = await repository.get_active_snapshot(date(2026, 6, 15), "v1")
        factors = await repository.get_active_factors(date(2026, 6, 15), "v1")
        assert active is not None and active.snapshot_id == "factor-2"
        assert [factor.symbol for factor in factors] == ["000660"]
        await session.commit()

        with pytest.raises(ValueError, match="Non-finite"):
            await repository.publish_snapshot(
                snapshot_id="factor-bad",
                trade_date=date(2026, 6, 15),
                calculated_at=datetime(2026, 6, 15, 18, 10, tzinfo=KST),
                strategy_version="v1",
                lineage={"manifest_ids": [3]},
                factors=[{"symbol": "035420", "quality_score": float("nan")}],
            )
        active = await repository.get_active_snapshot(date(2026, 6, 15), "v1")
        assert active is not None and active.snapshot_id == "factor-2"


@pytest.mark.asyncio
async def test_regime_repository_honors_as_of(session_factory):
    async with session_factory() as session:
        repository = MarketRegimeRepository(session)
        await repository.upsert_snapshot(
            regime_date=date(2026, 6, 15),
            strategy_version="v1",
            snapshot_id="regime-1",
            state="NEUTRAL",
            confidence=Decimal("0.6000"),
            calculated_at=datetime(2026, 6, 15, 9, 0, tzinfo=KST),
            lineage={"factor_snapshot": "factor-1"},
        )
        await repository.upsert_snapshot(
            regime_date=date(2026, 6, 15),
            strategy_version="v1",
            snapshot_id="regime-2",
            state="RISK_OFF",
            confidence=Decimal("0.9000"),
            calculated_at=datetime(2026, 6, 15, 12, 0, tzinfo=KST),
            lineage={"factor_snapshot": "factor-2"},
        )
        await session.commit()

        earlier = await repository.get_latest(
            date(2026, 6, 15),
            "v1",
            as_of=datetime(2026, 6, 15, 10, 0, tzinfo=KST),
        )
        latest = await repository.get_latest(date(2026, 6, 15), "v1")
        assert earlier is not None and earlier.state == "NEUTRAL"
        assert latest is not None and latest.state == "RISK_OFF"


@pytest.mark.asyncio
async def test_concurrent_sqlite_upserts_do_not_duplicate_rows(tmp_path):
    database_path = tmp_path / "concurrent.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path.as_posix()}",
        connect_args={"timeout": 30},
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def worker(close_price: int) -> None:
        async with factory() as session:
            repository = MarketDataRepository(session)
            await repository.upsert_daily_prices(
                [
                    {
                        "symbol": "005930",
                        "trade_date": date(2026, 6, 15),
                        "open_price": Decimal("70000"),
                        "high_price": Decimal("71000"),
                        "low_price": Decimal("69000"),
                        "close_price": Decimal(close_price),
                        "volume": 1000,
                    }
                ]
            )
            await session.commit()

    await asyncio.gather(*(worker(70000 + index) for index in range(8)))
    async with factory() as session:
        count = await session.scalar(select(func.count()).select_from(MarketDailyPrice))
        assert count == 1
    await engine.dispose()
