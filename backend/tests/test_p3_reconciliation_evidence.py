from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from backend.db.base import Base
from backend.db.models import Position, ReconciliationCheckpoint
from backend.execution.reconciler import ExecutionReconciler
from backend.execution.reconciliation_evidence import (
    ReconciliationCheckpointStatus,
    complete_reconciliation_checkpoint,
    has_unresolved_reconciliation_evidence,
    start_reconciliation_checkpoint,
)
from backend.trading.trading_modes import TradingMode


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 19, 14, 0, tzinfo=KST)


def live_auto_settings(**overrides):
    values = {
        "TRADING_MODE": TradingMode.LIVE_AUTO,
        "KIS_ENV": "real",
        "LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS": 300,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest_asyncio.fixture
async def evidence_db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def get_test_session():
        async with session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    try:
        yield session_factory, get_test_session
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_missing_reconciliation_evidence_blocks(evidence_db):
    _, get_test_session = evidence_db
    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW
        ) is True


@pytest.mark.asyncio
async def test_fresh_clean_authoritative_evidence_allows(evidence_db):
    _, get_test_session = evidence_db
    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        checkpoint_id = await start_reconciliation_checkpoint(
            trading_mode=TradingMode.LIVE_AUTO,
            broker_environment="real",
            now=NOW,
        )
        await complete_reconciliation_checkpoint(
            checkpoint_id,
            status=ReconciliationCheckpointStatus.CLEAN,
            mismatched_symbols=[],
            mismatched_orders=[],
            reason_code="RECONCILIATION_CLEAN",
            max_age_seconds=300,
            now=NOW + timedelta(seconds=1),
        )
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW + timedelta(seconds=2)
        ) is False


@pytest.mark.asyncio
async def test_stale_clean_evidence_blocks(evidence_db):
    _, get_test_session = evidence_db
    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        checkpoint_id = await start_reconciliation_checkpoint(
            trading_mode=TradingMode.LIVE_AUTO,
            broker_environment="real",
            now=NOW,
        )
        await complete_reconciliation_checkpoint(
            checkpoint_id,
            status=ReconciliationCheckpointStatus.CLEAN,
            mismatched_symbols=[],
            mismatched_orders=[],
            reason_code="RECONCILIATION_CLEAN",
            max_age_seconds=300,
            now=NOW,
        )
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW + timedelta(seconds=301)
        ) is True


@pytest.mark.asyncio
async def test_new_running_checkpoint_supersedes_previous_clean(evidence_db):
    _, get_test_session = evidence_db
    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        clean_id = await start_reconciliation_checkpoint(
            trading_mode=TradingMode.LIVE_AUTO,
            broker_environment="real",
            now=NOW,
        )
        await complete_reconciliation_checkpoint(
            clean_id,
            status=ReconciliationCheckpointStatus.CLEAN,
            mismatched_symbols=[],
            mismatched_orders=[],
            reason_code="RECONCILIATION_CLEAN",
            max_age_seconds=300,
            now=NOW,
        )
        await start_reconciliation_checkpoint(
            trading_mode=TradingMode.LIVE_AUTO,
            broker_environment="real",
            now=NOW + timedelta(seconds=1),
        )
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW + timedelta(seconds=2)
        ) is True


@pytest.mark.asyncio
async def test_mismatch_evidence_blocks_and_retains_counts(evidence_db):
    session_factory, get_test_session = evidence_db
    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        checkpoint_id = await start_reconciliation_checkpoint(
            trading_mode=TradingMode.LIVE_AUTO,
            broker_environment="real",
            now=NOW,
        )
        await complete_reconciliation_checkpoint(
            checkpoint_id,
            status=ReconciliationCheckpointStatus.MISMATCH,
            mismatched_symbols=["005930"],
            mismatched_orders=["client-order-1"],
            reason_code="RECONCILIATION_MISMATCH",
            max_age_seconds=300,
            now=NOW,
        )
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW
        ) is True

    async with session_factory() as session:
        record = (
            await session.execute(
                select(ReconciliationCheckpoint).where(
                    ReconciliationCheckpoint.checkpoint_id == checkpoint_id
                )
            )
        ).scalar_one()
        assert record.mismatched_symbol_count == 1
        assert record.mismatched_order_count == 1


@pytest.mark.asyncio
async def test_simulated_or_non_authoritative_evidence_never_unlocks(evidence_db):
    session_factory, get_test_session = evidence_db
    async with session_factory() as session:
        session.add(
            ReconciliationCheckpoint(
                checkpoint_id="REC-SIMULATED",
                status="CLEAN",
                is_authoritative=False,
                trading_mode=TradingMode.KIS_VIRTUAL,
                broker_environment="virtual",
                broker_name="KIS",
                started_at=NOW,
                completed_at=NOW,
                valid_until=NOW + timedelta(minutes=5),
                mismatched_symbol_count=0,
                mismatched_order_count=0,
                reason_code="SIMULATED_CHECK",
                details=None,
            )
        )
        await session.commit()

    with patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        assert await has_unresolved_reconciliation_evidence(
            settings=live_auto_settings(), now=NOW
        ) is True


class EmptyBrokerAdapter:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.call_count = 0

    async def get_positions(self):
        self.call_count += 1
        if self.error:
            raise self.error
        return []

    async def get_open_orders(self):
        self.call_count += 1
        if self.error:
            raise self.error
        return []


@pytest.mark.asyncio
async def test_live_auto_reconciler_persists_clean_checkpoint(evidence_db):
    session_factory, get_test_session = evidence_db
    adapter = EmptyBrokerAdapter()
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    settings = live_auto_settings()

    with patch("backend.config.get_settings", return_value=settings), patch(
        "backend.execution.reconciler.get_session", side_effect=get_test_session
    ), patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        result = await reconciler.reconcile()

    assert result.is_matched is True
    assert reconciler.is_halted is False
    async with session_factory() as session:
        records = list(
            (
                await session.execute(select(ReconciliationCheckpoint))
            ).scalars()
        )
        assert len(records) == 1
        assert records[0].status == "CLEAN"
        assert records[0].is_authoritative is True


@pytest.mark.asyncio
async def test_live_auto_reconciler_persists_mismatch(evidence_db):
    session_factory, get_test_session = evidence_db
    async with session_factory() as session:
        session.add(Position(symbol="005930", quantity=10, avg_price=70000.0))
        await session.commit()

    reconciler = ExecutionReconciler(broker_adapter=EmptyBrokerAdapter())
    settings = live_auto_settings()
    with patch("backend.config.get_settings", return_value=settings), patch(
        "backend.execution.reconciler.get_session", side_effect=get_test_session
    ), patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ):
        result = await reconciler.reconcile()

    assert result.is_matched is False
    assert reconciler.is_halted is True
    async with session_factory() as session:
        record = (
            await session.execute(select(ReconciliationCheckpoint))
        ).scalar_one()
        assert record.status == "MISMATCH"
        assert record.mismatched_symbol_count == 1


@pytest.mark.asyncio
async def test_evidence_finalize_failure_cancels_clean_result(evidence_db):
    _, get_test_session = evidence_db
    reconciler = ExecutionReconciler(broker_adapter=EmptyBrokerAdapter())
    settings = live_auto_settings()
    with patch("backend.config.get_settings", return_value=settings), patch(
        "backend.execution.reconciler.get_session", side_effect=get_test_session
    ), patch(
        "backend.execution.reconciliation_evidence.get_session",
        side_effect=get_test_session,
    ), patch(
        "backend.execution.reconciler.complete_reconciliation_checkpoint",
        side_effect=RuntimeError("write failed"),
    ):
        result = await reconciler.reconcile()

    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert "could not be finalized" in result.message


@pytest.mark.asyncio
async def test_evidence_start_failure_prevents_broker_calls():
    adapter = EmptyBrokerAdapter()
    reconciler = ExecutionReconciler(broker_adapter=adapter)
    with patch(
        "backend.config.get_settings", return_value=live_auto_settings()
    ), patch(
        "backend.execution.reconciler.start_reconciliation_checkpoint",
        side_effect=RuntimeError("write failed"),
    ):
        result = await reconciler.reconcile()

    assert result.is_matched is False
    assert reconciler.is_halted is True
    assert adapter.call_count == 0
    assert "could not be started" in result.message
